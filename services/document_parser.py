import codecs
import hashlib
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

_UTF16_BOMS = (codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)


@dataclass(frozen=True)
class ParsedDocument:
    name: str
    content_hash: str | None = None  # SHA-256 of the raw file bytes
    text: str = ""  # extracted text, never cleaned or normalized
    error_code: str | None = None
    error_message: str | None = None

    @property
    def ok(self) -> bool:
        return self.error_code is None


class ParseError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


# ---------- format-specific parsers ----------

def _parse_txt(path: Path) -> str:
    data = path.read_bytes()
    if data.startswith(_UTF16_BOMS):
        return data.decode("utf-16")
    if b"\x00" in data:
        raise ParseError("TYPE_MISMATCH", "file looks binary, not text")
    try:
        return data.decode("utf-8-sig")  # the BOM is not part of the content
    except UnicodeDecodeError:
        # Assumption: non-UTF files are Windows Arabic/Persian (cp1256).
        return data.decode("cp1256")


def _parse_pdf(path: Path) -> str:
    from pypdf import PdfReader

    reader = PdfReader(path)
    if reader.is_encrypted and not reader.decrypt(""):
        raise ParseError("ENCRYPTED", "PDF is password protected")
    # "\n" separates pages
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def _docx_blocks(element, parent) -> Iterator[str]:
    """Yield paragraphs and table rows in document order."""
    from docx.oxml.ns import qn
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    for child in element.iterchildren():
        if child.tag == qn("w:p"):
            yield Paragraph(child, parent).text
        elif child.tag == qn("w:tbl"):
            seen = set()  # a merged cell exists once in the file
            for row in Table(child, parent).rows:
                cells: list[str] = []
                for cell in row.cells:
                    if cell._tc in seen:
                        continue
                    seen.add(cell._tc)
                    cells.append("\n".join(_docx_blocks(cell._tc, cell)))
                yield "\t".join(cells)  # tab separates cells
        elif child.tag == qn("w:sdt"):  # content controls
            content = child.find(qn("w:sdtContent"))
            if content is not None:
                yield from _docx_blocks(content, parent)


def _parse_docx(path: Path) -> str:
    from docx import Document

    document = Document(str(path))
    lines = list(_docx_blocks(document.element.body, document))

    # Headers and footers are appended after the body
    for section in document.sections:
        for part in (
            section.header, section.first_page_header, section.even_page_header,
            section.footer, section.first_page_footer, section.even_page_footer,
        ):
            if not part.is_linked_to_previous:
                lines.extend(_docx_blocks(part._element, part))
    return "\n".join(lines)


def _parse_xlsx(path: Path) -> str:
    from openpyxl import load_workbook

    # data_only=True reads the cached result of formulas
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        # Empty cells are kept so that columns stay aligned
        return "\n".join(
            "\t".join("" if value is None else str(value) for value in row)
            for sheet in workbook.worksheets
            for row in sheet.iter_rows(values_only=True)
        )
    finally:
        workbook.close()


_PARSERS: dict[str, Callable[[Path], str]] = {
    ".txt": _parse_txt,
    ".pdf": _parse_pdf,
    ".docx": _parse_docx,
    ".xlsx": _parse_xlsx,
}


# ---------- dispatching ----------

def _check_magic(path: Path, ext: str) -> None:
    """Reject binary formats whose content does not match the extension."""
    with path.open("rb") as handle:
        head = handle.read(1024)
    if ext == ".pdf" and b"%PDF-" not in head:
        raise ParseError("TYPE_MISMATCH", "file does not look like a PDF")
    if ext in {".docx", ".xlsx"} and not head.startswith(b"PK\x03\x04"):
        raise ParseError("TYPE_MISMATCH", f"file does not look like a {ext} document")


def parse_file(path: Path) -> str:
    """Return the content of one file as a single string."""
    ext = path.suffix.lower()
    parse = _PARSERS.get(ext)
    if parse is None:
        raise ParseError("UNSUPPORTED_TYPE", f"unsupported file type: {ext or 'none'}")
    _check_magic(path, ext)
    text = parse(path)
    if not text.strip():  # check only; the text itself is not modified
        raise ParseError("NO_TEXT", "no text found (empty or scanned file)")
    return text


def _parse_safely(path: Path) -> ParsedDocument:
    """One bad file must not stop the others."""
    content_hash = None
    try:
        content_hash = hashlib.sha256(path.read_bytes()).hexdigest()
        return ParsedDocument(path.name, content_hash, parse_file(path))
    except Exception as exc:
        code = exc.code if isinstance(exc, ParseError) else type(exc).__name__
        return ParsedDocument(
            path.name, content_hash, error_code=code, error_message=str(exc)
        )


# ---------- folder handling ----------

def _sort_key(path: Path) -> tuple[list, str]:
    # Natural order (doc_2 before doc_10); the raw name breaks ties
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
    """Public entry point: parse the files of a folder one by one, in order."""
    files = discover_files(Path(folder))  # an invalid folder fails immediately
    return (_parse_safely(path) for path in files)