"""Tests for parser.py: one group per file format, then folder handling."""
import hashlib

import pytest

from services.document_parser import ParseError, ParsedDocument, discover_files, parse_file, parse_folder

PERSIAN = "مدیرعامل: علی رضایی\nکد ملی: 0012345678"


def parse_single(path):
    """Parse the only file of a folder through the public API."""
    (document,) = parse_folder(path.parent)
    return document


def cells(document, table=0):
    """Cell values of a table, read back through the recorded spans."""
    return [[document.text[s:e] for s, e in row] for row in document.tables[table]]


# ---------- TXT ----------

class TestTxt:
    def test_utf8(self, tmp_path):
        path = tmp_path / "a.txt"
        path.write_bytes(PERSIAN.encode("utf-8"))
        document = parse_single(path)
        assert document.ok
        assert document.text == PERSIAN
        assert document.tables == ()

    def test_utf8_bom_is_not_part_of_content(self, tmp_path):
        path = tmp_path / "a.txt"
        path.write_bytes(b"\xef\xbb\xbf" + PERSIAN.encode("utf-8"))
        assert parse_single(path).text == PERSIAN

    def test_line_endings_are_preserved(self, tmp_path):
        path = tmp_path / "a.txt"
        path.write_bytes(b"line1\r\nline2\rline3\n")
        assert parse_single(path).text == "line1\r\nline2\rline3\n"

    def test_utf16(self, tmp_path):
        path = tmp_path / "a.txt"
        path.write_bytes(PERSIAN.encode("utf-16"))  # includes a BOM
        assert parse_single(path).text == PERSIAN

    def test_cp1256_fallback(self, tmp_path):
        text = "مدير عامل"  # Arabic letters only: cp1256 has no Persian "ی"
        path = tmp_path / "a.txt"
        path.write_bytes(text.encode("cp1256"))
        assert parse_single(path).text == text

    def test_binary_content_is_rejected(self, tmp_path):
        path = tmp_path / "a.txt"
        path.write_bytes(b"abc\x00\x01def")
        document = parse_single(path)
        assert not document.ok
        assert document.error_code == "TYPE_MISMATCH"

    @pytest.mark.parametrize("content", [b"", b"  \n\t\n"])
    def test_blank_file_has_no_text(self, tmp_path, content):
        path = tmp_path / "a.txt"
        path.write_bytes(content)
        assert parse_single(path).error_code == "NO_TEXT"


# ---------- DOCX ----------

class TestDocx:
    @pytest.fixture
    def Document(self):
        return pytest.importorskip("docx").Document

    def test_paragraphs_in_order(self, tmp_path, Document):
        doc = Document()
        doc.add_paragraph("اول")
        doc.add_paragraph("")
        doc.add_paragraph("دوم")
        doc.save(tmp_path / "a.docx")
        document = parse_single(tmp_path / "a.docx")
        assert document.ok
        assert document.text == "اول\n\nدوم\n"  # empty paragraph is kept
        assert document.tables == ()

    def test_table_between_paragraphs(self, tmp_path, Document):
        doc = Document()
        doc.add_paragraph("before")
        table = doc.add_table(rows=2, cols=2)
        for r, row in enumerate([["a", "b"], ["c", "d"]]):
            for c, value in enumerate(row):
                table.cell(r, c).text = value
        doc.add_paragraph("after")
        doc.save(tmp_path / "a.docx")

        document = parse_single(tmp_path / "a.docx")
        assert document.text == "before\na\tb\nc\td\nafter\n"
        assert len(document.tables) == 1
        assert cells(document) == [["a", "b"], ["c", "d"]]

    def test_merged_cell_is_read_once(self, tmp_path, Document):
        doc = Document()
        table = doc.add_table(rows=2, cols=2)
        table.cell(0, 0).merge(table.cell(0, 1))
        table.cell(0, 0).text = "merged"
        table.cell(1, 0).text = "c"
        table.cell(1, 1).text = "d"
        doc.save(tmp_path / "a.docx")

        document = parse_single(tmp_path / "a.docx")
        assert cells(document) == [["merged", ""], ["c", "d"]]

    def test_header_is_appended_after_body(self, tmp_path, Document):
        doc = Document()
        doc.add_paragraph("body")
        doc.sections[0].header.paragraphs[0].text = "HEADER"
        doc.save(tmp_path / "a.docx")

        text = parse_single(tmp_path / "a.docx").text
        assert "HEADER" in text
        assert text.index("body") < text.index("HEADER")

    def test_empty_document_has_no_text(self, tmp_path, Document):
        Document().save(tmp_path / "a.docx")
        assert parse_single(tmp_path / "a.docx").error_code == "NO_TEXT"


# ---------- XLSX ----------

class TestXlsx:
    @pytest.fixture
    def Workbook(self):
        return pytest.importorskip("openpyxl").Workbook

    def test_rows_none_and_numbers(self, tmp_path, Workbook):
        wb = Workbook()
        ws = wb.active
        ws.append(["a", None, 3])
        ws.append([1.5, "b", "c"])
        wb.save(tmp_path / "a.xlsx")

        document = parse_single(tmp_path / "a.xlsx")
        assert document.ok
        assert document.text == "a\t\t3\n1.5\tb\tc\n"  # empty cell keeps its column
        assert cells(document) == [["a", "", "3"], ["1.5", "b", "c"]]

    def test_each_sheet_is_a_table(self, tmp_path, Workbook):
        wb = Workbook()
        wb.active.title = "A"
        wb.active.append(["x", "y"])
        wb.create_sheet("B").append(["z", "w"])
        wb.save(tmp_path / "a.xlsx")

        document = parse_single(tmp_path / "a.xlsx")
        assert len(document.tables) == 2
        assert cells(document, 0) == [["x", "y"]]
        assert cells(document, 1) == [["z", "w"]]

    def test_text_cells_keep_leading_zeros(self, tmp_path, Workbook):
        wb = Workbook()
        wb.active.append(["علی رضایی", "0012345678"])
        wb.save(tmp_path / "a.xlsx")
        assert cells(parse_single(tmp_path / "a.xlsx")) == [["علی رضایی", "0012345678"]]

    def test_empty_workbook_has_no_text(self, tmp_path, Workbook):
        Workbook().save(tmp_path / "a.xlsx")
        assert parse_single(tmp_path / "a.xlsx").error_code == "NO_TEXT"


# ---------- PDF ----------

class TestPdf:
    @pytest.fixture
    def canvas(self):
        pytest.importorskip("pdfplumber")
        pytest.importorskip("bidi")
        return pytest.importorskip("reportlab.pdfgen.canvas")

    def test_text_pages(self, tmp_path, canvas):
        pdf = canvas.Canvas(str(tmp_path / "a.pdf"))
        pdf.drawString(72, 750, "Hello world")
        pdf.showPage()
        pdf.drawString(72, 750, "Second page")
        pdf.save()

        document = parse_single(tmp_path / "a.pdf")
        assert document.ok
        assert document.text == "Hello world\nSecond page\n"
        assert document.tables == ()

    def test_table_cells_are_separated(self, tmp_path, canvas):
        pdf = canvas.Canvas(str(tmp_path / "a.pdf"))
        pdf.drawString(50, 750, "Intro")
        pdf.grid([50, 150, 250], [700, 670, 640])  # 2 rows x 2 columns
        pdf.drawString(55, 680, "Name")
        pdf.drawString(155, 680, "Role")
        pdf.drawString(55, 650, "Ali")
        pdf.drawString(155, 650, "CEO")
        pdf.drawString(50, 600, "Outro")
        pdf.save()

        document = parse_single(tmp_path / "a.pdf")
        assert len(document.tables) == 1
        assert cells(document) == [["Name", "Role"], ["Ali", "CEO"]]
        assert document.text == "Intro\nName\tRole\nAli\tCEO\nOutro\n"

    def test_text_without_rtl_is_not_reordered(self):
        pytest.importorskip("bidi")
        from parser import _logical_order

        assert _logical_order("Hello world\n1234") == "Hello world\n1234"


# ---------- errors and dispatching ----------

class TestErrors:
    @pytest.mark.parametrize(
        ("name", "content", "code"),
        [
            ("a.doc", b"abc", "UNSUPPORTED_TYPE"),
            ("a", b"abc", "UNSUPPORTED_TYPE"),
            ("a.pdf", b"this is not a pdf", "TYPE_MISMATCH"),
            ("a.docx", b"this is not a zip", "TYPE_MISMATCH"),
            ("a.xlsx", b"this is not a zip", "TYPE_MISMATCH"),
        ],
    )
    def test_error_codes(self, tmp_path, name, content, code):
        path = tmp_path / name
        path.write_bytes(content)
        document = parse_single(path)
        assert not document.ok
        assert document.error_code == code
        assert document.error_message
        assert document.text == ""

    def test_parse_file_raises_parse_error(self, tmp_path):
        path = tmp_path / "a.doc"
        path.write_bytes(b"abc")
        with pytest.raises(ParseError) as info:
            parse_file(path)
        assert info.value.code == "UNSUPPORTED_TYPE"

    def test_corrupt_zip_is_reported_not_raised(self, tmp_path):
        pytest.importorskip("openpyxl")
        path = tmp_path / "a.xlsx"
        path.write_bytes(b"PK\x03\x04 corrupt")
        document = parse_single(path)
        assert not document.ok
        assert document.error_code

    def test_extension_is_case_insensitive(self, tmp_path):
        path = tmp_path / "A.TXT"
        path.write_bytes(b"hello")
        assert parse_single(path).text == "hello"

    def test_default_document_is_ok(self):
        assert ParsedDocument("a.txt").ok


# ---------- folder handling ----------

class TestFolder:
    def test_natural_order(self, tmp_path):
        for name in ["doc_10.txt", "doc_2.txt", "doc_1.txt"]:
            (tmp_path / name).write_bytes(b"x")
        assert [p.name for p in discover_files(tmp_path)] == [
            "doc_1.txt", "doc_2.txt", "doc_10.txt",
        ]
        assert [d.name for d in parse_folder(tmp_path)] == [
            "doc_1.txt", "doc_2.txt", "doc_10.txt",
        ]

    def test_hidden_lock_files_and_folders_are_skipped(self, tmp_path):
        (tmp_path / "ok.txt").write_bytes(b"x")
        (tmp_path / ".hidden.txt").write_bytes(b"x")
        (tmp_path / "~$lock.docx").write_bytes(b"x")
        (tmp_path / "sub").mkdir()
        assert [d.name for d in parse_folder(tmp_path)] == ["ok.txt"]

    def test_invalid_folder_fails_immediately(self, tmp_path):
        with pytest.raises(NotADirectoryError):
            parse_folder(tmp_path / "missing")  # no iteration needed

    def test_bad_file_does_not_stop_others(self, tmp_path):
        (tmp_path / "doc_1.txt").write_bytes(b"first")
        (tmp_path / "doc_2.pdf").write_bytes(b"not a pdf")
        (tmp_path / "doc_3.txt").write_bytes(b"third")
        documents = list(parse_folder(tmp_path))
        assert [d.ok for d in documents] == [True, False, True]
        assert [d.text for d in documents] == ["first", "", "third"]

    def test_content_hash(self, tmp_path):
        (tmp_path / "a.txt").write_bytes(b"hello")
        (tmp_path / "b.pdf").write_bytes(b"not a pdf")
        good, bad = parse_folder(tmp_path)
        assert good.content_hash == hashlib.sha256(b"hello").hexdigest()
        assert bad.content_hash == hashlib.sha256(b"not a pdf").hexdigest()

    def test_same_content_gives_same_hash_regardless_of_name(self, tmp_path):
        (tmp_path / "a.txt").write_bytes(b"same")
        (tmp_path / "b.txt").write_bytes(b"same")
        first, second = parse_folder(tmp_path)
        assert first.content_hash == second.content_hash

    def test_parsing_twice_gives_identical_results(self, tmp_path):
        (tmp_path / "doc_1.txt").write_bytes(PERSIAN.encode("utf-8"))
        (tmp_path / "doc_2.pdf").write_bytes(b"not a pdf")
        assert list(parse_folder(tmp_path)) == list(parse_folder(tmp_path))