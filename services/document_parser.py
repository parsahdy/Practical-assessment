"""Parsers for every supported file type.

Text contract (the extractor relies on it):
  * a TAB is always a cell boundary (table cell, or a wide gap inside a line)
  * a NEWLINE is always a row / line / paragraph boundary
  * `tables` holds the (start, end) span of every cell, so a cell value is
    text[start:end]
Nothing is normalized or cleaned here: values stay exactly as in the file.
"""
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
_CELL_BREAKS = re.compile(r"\s*[\r\n\t\v\f]+\s*")

# A horizontal gap wider than this many font sizes separates two cells.
_GAP_FACTOR = 1.5
# Words whose vertical centers differ by less than this are on the same line.
_LINE_TOLERANCE = 3.0
# A borderless table needs at least this many cells per line.
_MIN_TABLE_COLUMNS = 3


@dataclass(frozen=True)
class ParsedDocument:
    """The contract between the parser and the rest of the pipeline."""

    name: str
    content_hash: str | None = None  # SHA-256 of the raw file bytes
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


def _clean_cell(value: str) -> str:
    """One cell is one line: inner line breaks and tabs become one space."""
    return _CELL_BREAKS.sub(" ", value).strip()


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
            values = list(values)
            if not any(value.strip() for value in values):
                continue  # empty rows carry nothing
            cells = []
            for number, value in enumerate(values):
                if number:
                    self.add("\t")
                cells.append(self.add(value))
            self.add("\n")
            rows.append(tuple(cells))
        if rows:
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

def _logical_line(visual: str) -> str:
    """pdfplumber reads glyphs left to right; restore RTL reading order."""
    if not _RTL.search(visual):
        return visual
    from bidi.algorithm import get_display

    return get_display(visual, base_dir="R")


def _cell_text(raw: str | None) -> str:
    """Text of one table cell in reading order, wrapped lines joined by a space."""
    lines = (_logical_line(line).strip() for line in (raw or "").split("\n"))
    return _clean_cell(" ".join(line for line in lines if line))


def _in_band(top: float, bottom: float) -> Callable[[dict], bool]:
    def inside(obj: dict) -> bool:
        if obj.get("object_type") != "char":
            return False
        return top <= (obj["top"] + obj["bottom"]) / 2 < bottom

    return inside


# -- running text: lines split into cells at wide gaps --

def _group_lines(words: list[dict]) -> list[list[dict]]:
    lines: list[dict] = []
    for word in sorted(words, key=lambda w: (w["top"], w["x0"])):
        center = (word["top"] + word["bottom"]) / 2
        if lines and abs(center - lines[-1]["center"]) <= _LINE_TOLERANCE:
            line = lines[-1]
            line["words"].append(word)
            line["center"] += (center - line["center"]) / len(line["words"])
        else:
            lines.append({"center": center, "words": [word]})
    return [line["words"] for line in lines]


def _split_cells(words: list[dict]) -> list[list[dict]]:
    """Split one visual line (left to right) where the gap is very wide."""
    words = sorted(words, key=lambda w: w["x0"])
    groups = [[words[0]]]
    for previous, word in zip(words, words[1:]):
        size = max(previous.get("size") or 10, word.get("size") or 10)
        if word["x0"] - previous["x1"] > _GAP_FACTOR * size:
            groups.append([word])
        else:
            groups[-1].append(word)
    return groups


def _band_lines(page, top: float, bottom: float) -> list[list[tuple[float, float, str]]]:
    """Lines of a page band. A line is a list of (x0, x1, text) cells in reading order."""
    words = page.filter(_in_band(top, bottom)).extract_words(extra_attrs=["size"])
    lines = []
    for line_words in _group_lines(words):
        cells = []
        for group in _split_cells(line_words):
            visual = " ".join(word["text"] for word in group)
            text = _clean_cell(_logical_line(visual))
            if text:
                cells.append((group[0]["x0"], max(w["x1"] for w in group), text))
        if any(_RTL.search(text) for _, _, text in cells):
            cells.reverse()  # rightmost cell is read first
        if cells:
            lines.append(cells)
    return lines


def _same_columns(upper: list, lower: list) -> bool:
    return len(upper) == len(lower) and all(
        a[0] < b[1] and b[0] < a[1] for a, b in zip(upper, lower)
    )


def _table_run_end(lines: list, start: int) -> int:
    """End of the run of aligned multi-cell lines that begins at `start`."""
    if len(lines[start]) < _MIN_TABLE_COLUMNS:
        return start + 1
    end = start + 1
    while end < len(lines) and _same_columns(lines[end - 1], lines[end]):
        end += 1
    return end


def _add_band(builder: _TextBuilder, page, top: float, bottom: float) -> None:
    lines = _band_lines(page, top, bottom)
    index = 0
    while index < len(lines):
        end = _table_run_end(lines, index)
        if end - index >= 2:  # borderless table
            builder.add_table([[text for _, _, text in line] for line in lines[index:end]])
        else:
            end = index + 1
            builder.add_line("\t".join(text for _, _, text in lines[index]))
        index = end


# -- ruled tables --

def _first_data_row(raw: list[list]) -> int | None:
    """Index of the first row that is mostly filled (header rows are sparse)."""
    width = max((len(row) for row in raw), default=0)
    needed = max(2, (width + 1) // 2)
    for number, row in enumerate(raw):
        if sum(1 for cell in row if (cell or "").strip()) >= needed:
            return number
    return None


def _header_is_jammed(rows: list[list]) -> bool:
    """A multi-line header squeezed into a few cells (merged header cells)."""
    return any((cell or "").count("\n") >= 2 for row in rows for cell in row)


def _column_bounds(table) -> list[tuple[float, float]] | None:
    """x-ranges of the columns, taken from the last row that has every cell."""
    for row in reversed(table.rows):
        cells = list(row.cells)
        if cells and all(cell is not None for cell in cells):
            return [(cell[0], cell[2]) for cell in cells]
    return None


def _row_top(row) -> float | None:
    tops = [cell[1] for cell in row.cells if cell is not None]
    return min(tops) if tops else None


def _rebuild_header(page, table, first_data: int, width: int) -> list[str] | None:
    """Read the header word by word: a whole word belongs to one column."""
    columns = _column_bounds(table)
    data_top = _row_top(table.rows[first_data])
    if not columns or len(columns) != width or data_top is None:
        return None

    words = page.filter(_in_band(table.bbox[1], data_top)).extract_words()
    per_column: list[list[dict]] = [[] for _ in columns]
    for word in words:
        center = (word["x0"] + word["x1"]) / 2
        for index, (x0, x1) in enumerate(columns):
            if x0 <= center < x1:
                per_column[index].append(word)
                break

    header = []
    for column_words in per_column:
        lines = [
            _logical_line(" ".join(w["text"] for w in sorted(line, key=lambda w: w["x0"])))
            for line in _group_lines(column_words)
        ]
        header.append(_clean_cell(" ".join(lines)))
    return header if any(header) else None


def _pdf_table_grid(page, table) -> list[list[str]]:
    raw = table.extract()
    grid = [[_cell_text(cell) for cell in row] for row in raw]
    first_data = _first_data_row(raw)
    if first_data and _header_is_jammed(raw[:first_data]):
        header = _rebuild_header(page, table, first_data, max(len(r) for r in raw))
        if header:
            grid = [header] + grid[first_data:]
    if any(_RTL.search(cell) for row in grid for cell in row):
        grid = [row[::-1] for row in grid]  # right-to-left columns
    return grid


def _parse_pdf(path: Path) -> tuple[str, tuple[Table, ...]]:
    import pdfplumber

    builder = _TextBuilder()
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            top = float("-inf")
            for table in sorted(page.find_tables(), key=lambda t: t.bbox[1]):
                _, table_top, _, table_bottom = table.bbox
                _add_band(builder, page, top, table_top)
                builder.add_table(_pdf_table_grid(page, table))
                top = max(top, table_bottom)
            _add_band(builder, page, top, float("inf"))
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
            values.append(_clean_cell(_flatten(_docx_blocks(cell._tc, cell))))
        grid.append(values)
    return grid


def _flatten(blocks: Iterable[str | list[list[str]]]) -> str:
    return "\n".join(
        block if isinstance(block, str) else "\n".join(" ".join(r) for r in block)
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

def _xlsx_value(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))  # 300000000.0 -> 300000000
    return _clean_cell(str(value))


def _xlsx_rows(sheet) -> Iterator[list[str]]:
    for row in sheet.iter_rows(values_only=True):
        values = [_xlsx_value(value) for value in row]
        while values and not values[-1]:
            values.pop()  # trailing empty cells carry nothing
        yield values


def _parse_xlsx(path: Path) -> tuple[str, tuple[Table, ...]]:
    from openpyxl import load_workbook

    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        builder = _TextBuilder()
        for sheet in workbook.worksheets:
            builder.add_table(_xlsx_rows(sheet))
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