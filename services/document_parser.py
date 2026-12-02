import codecs
import hashlib
import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

Span = tuple[int, int]  # (start, end) offsets in the document text
Table = tuple[tuple[Span, ...], ...]  # rows -> cells

_UTF16_BOMS = (codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)
_RTL = re.compile(r"[\u0590-\u08FF\uFB1D-\uFDFF\uFE70-\uFEFC]")


@dataclass(frozen=True)
class ParsedDocument:
    """The contract between the parser and the rest of the pipeline."""

    name: str
    content_hash: str | None = None  
    text: str = ""
    tables: tuple[Table, ...] = ()
    error_code: str | None = None
    error_message: str | None = None

    @property
    def ok(self) -> bool:
        return self.error_code is None


class ParseError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class _TextBuilder:
    """Builds the document text and remembers where every table cell is."""

    def __init__(self) -> None:
        self._parts: list[str] = []
        self._length = 0
        self._tables: list[Table] = []

    def add(self, value: str) -> Span:
        start = self._length
        self._parts.append(value)
        self._length += len(value)
        return start, self._length

    def add_line(self, value: str) -> None:
        self.add(value)
        self.add("\n")

    def add_table(self, grid: Iterable[Iterable[str]]) -> None:
        rows = []
        for values in grid:
            cells = []
            for number, value in enumerate(values):
                if number:
                    self.add("\t")
                cells.append(self.add(value))
            self.add("\n")
            rows.append(tuple(cells))
        self._tables.append(tuple(rows))

    def build(self) -> tuple[str, tuple[Table, ...]]:
        return "".join(self._parts), tuple(self._tables)


# ---------- TXT ----------

def _parse_txt(path: Path) -> tuple[str, tuple[Table, ...]]:
    data = path.read_bytes()
    if data.startswith(_UTF16_BOMS):
        return data.decode("utf-16"), ()
    if b"\x00" in data:
        raise ParseError("TYPE_MISMATCH", "file looks binary, not text")
    try:
        return data.decode("utf-8-sig"), ()
    except UnicodeDecodeError:
        # Assumption: non-UTF files are Windows Arabic/Persian (cp1256).
        return data.decode("cp1256"), ()


# ---------- PDF ----------

def _logical_order(visual: str) -> str:
    """pdfplumber reads glyphs left to right; restore RTL reading order."""
    from bidi.algorithm import get_display

    return "\n".join(
        get_display(line, base_dir="R") if _RTL.search(line) else line
        for line in visual.split("\n")
    )


def _pdf_band(page, top: float, bottom: float) -> str:
    """Text located between two vertical positions of a page."""
    def inside(obj) -> bool:
        if obj.get("object_type") != "char":
            return False
        return top <= (obj["top"] + obj["bottom"]) / 2 < bottom

    return _logical_order(page.filter(inside).extract_text() or "")


def _parse_pdf(path: Path) -> tuple[str, tuple[Table, ...]]:
    import pdfplumber

    builder = _TextBuilder()
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            top = float("-inf")
            for table in sorted(page.find_tables(), key=lambda t: t.bbox[1]):
                _, table_top, _, table_bottom = table.bbox
                before = _pdf_band(page, top, table_top)
                if before:
                    builder.add_line(before)
                grid = [
                    [_logical_order(cell or "") for cell in row]
                    for row in table.extract()
                ]
                if any(_RTL.search(cell) for row in grid for cell in row):
                    grid = [row[::-1] for row in grid]  # right-to-left columns
                builder.add_table(grid)
                top = max(top, table_bottom)
            after = _pdf_band(page, top, float("inf"))
            if after:
                builder.add_line(after)
    return builder.build()


# ---------- DOCX ----------

def _docx_blocks(element, parent) -> Iterator[str | list[list[str]]]:
    """Yield paragraphs (str) and tables (grid) in document order."""
    from docx.oxml.ns import qn
    from docx.table import Table as DocxTable
    from docx.text.paragraph import Paragraph

    for child in element.iterchildren():
        if child.tag == qn("w:p"):
            yield Paragraph(child, parent).text
        elif child.tag == qn("w:tbl"):
            yield _docx_grid(DocxTable(child, parent))
        elif child.tag == qn("w:sdt"):  # content controls
            content = child.find(qn("w:sdtContent"))
            if content is not None:
                yield from _docx_blocks(content, parent)


def _docx_grid(table) -> list[list[str]]:
    seen = set()
    grid = []
    for row in table.rows:
        values = []
        for cell in row.cells:
            if cell._tc in seen:
                values.append("")  # merged cell: keep columns aligned
                continue
            seen.add(cell._tc)
            values.append(_flatten(_docx_blocks(cell._tc, cell)))
        grid.append(values)
    return grid


def _flatten(blocks: Iterable[str | list[list[str]]]) -> str:
    return "\n".join(
        block if isinstance(block, str) else "\n".join("\t".join(r) for r in block)
        for block in blocks
    )


def _parse_docx(path: Path) -> tuple[str, tuple[Table, ...]]:
    from docx import Document

    document = Document(str(path))
    blocks = list(_docx_blocks(document.element.body, document))
    for section in document.sections:
        for part in (
            section.header, section.first_page_header, section.even_page_header,
            section.footer, section.first_page_footer, section.even_page_footer,
        ):
            if not part.is_linked_to_previous:
                blocks.extend(_docx_blocks(part._element, part))

    builder = _TextBuilder()
    for block in blocks:
        if isinstance(block, str):
            builder.add_line(block)
        else:
            builder.add_table(block)
    return builder.build()


# ---------- XLSX ----------

def _parse_xlsx(path: Path) -> tuple[str, tuple[Table, ...]]:
    from openpyxl import load_workbook

    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        builder = _TextBuilder()
        for sheet in workbook.worksheets:
            builder.add_table(
                ["" if value is None else str(value) for value in row]
                for row in sheet.iter_rows(values_only=True)
            )
        return builder.build()
    finally:
        workbook.close()


_PARSERS: dict[str, Callable[[Path], tuple[str, tuple[Table, ...]]]] = {
    ".txt": _parse_txt,
    ".pdf": _parse_pdf,
    ".docx": _parse_docx,
    ".xlsx": _parse_xlsx,
}


# ---------- dispatching ----------

def _check_magic(path: Path, ext: str) -> None:
    with path.open("rb") as handle:
        head = handle.read(1024)
    if ext == ".pdf" and b"%PDF-" not in head:
        raise ParseError("TYPE_MISMATCH", "file does not look like a PDF")
    if ext in {".docx", ".xlsx"} and not head.startswith(b"PK\x03\x04"):
        raise ParseError("TYPE_MISMATCH", f"file does not look like a {ext} document")


def parse_file(path: Path) -> tuple[str, tuple[Table, ...]]:
    ext = path.suffix.lower()
    parse = _PARSERS.get(ext)
    if parse is None:
        raise ParseError("UNSUPPORTED_TYPE", f"unsupported file type: {ext or 'none'}")
    _check_magic(path, ext)
    text, tables = parse(path)
    if not text.strip():
        raise ParseError("NO_TEXT", "no text found (empty or scanned file)")
    return text, tables


def _parse_safely(path: Path) -> ParsedDocument:
    """One bad file must not stop the others."""
    content_hash = None
    try:
        content_hash = hashlib.sha256(path.read_bytes()).hexdigest()
        text, tables = parse_file(path)
        return ParsedDocument(path.name, content_hash, text, tables)
    except Exception as exc:
        code = exc.code if isinstance(exc, ParseError) else type(exc).__name__
        return ParsedDocument(
            path.name, content_hash, error_code=code, error_message=str(exc)
        )


# ---------- folder handling ----------

def _sort_key(path: Path) -> tuple[list, str]:
    parts = re.split(r"(\d+)", path.name.lower())
    return [int(p) if p.isdecimal() else p for p in parts], path.name


def discover_files(folder: Path) -> list[Path]:
    if not folder.is_dir():
        raise NotADirectoryError(f"not a folder: {folder}")
    files = (
        p for p in folder.iterdir()
        if p.is_file() and not p.name.startswith((".", "~$"))
    )
    return sorted(files, key=_sort_key)


def parse_folder(folder: str | Path) -> Iterator[ParsedDocument]:
    files = discover_files(Path(folder))
    return (_parse_safely(path) for path in files)