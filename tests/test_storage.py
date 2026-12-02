"""Tests for raw_storage.py: one JSON file per document, idempotent and atomic."""
import json
import os

import pytest

import services.raw_storage
from services.raw_storage import DEFAULT_OUTPUT_DIR, save_raw_extractions


def person(doc, name="علی رضایی", position=10):
    return {
        "doc": doc, "type": "person",
        "name": {"text": name, "position": position},
        "national_id": None,
        "role": {"text": "مدیرعامل", "position": position + 20},
        "appointment_date": None,
        "organization": {"text": "شرکت نمونه", "position": 3},
        "represented_organization": None,
        "multi_company_executive": None,
        "over_three_companies_non_executive": {"text": "خیر", "position": position + 40},
    }


def organization(doc, name="شرکت نمونه", position=3):
    return {
        "doc": doc, "type": "organization",
        "name": {"text": name, "position": position},
        "registration_number": {"text": "33371", "position": position + 20},
        "national_id": None, "industry_code": None, "stock_symbol": None,
        "shareholders": [{"text": "شرکت الف", "position": 200}],
    }


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def files_in(folder):
    return sorted(p.name for p in folder.iterdir())


# ---------- files and content ----------

class TestFiles:
    def test_one_file_per_document(self, tmp_path):
        records = [person("doc_1.txt"), person("doc_2.pdf"), organization("doc_1.txt")]
        paths = save_raw_extractions(records, tmp_path)

        assert files_in(tmp_path) == ["doc_1.txt.json", "doc_2.pdf.json"]
        assert sorted(p.name for p in paths) == files_in(tmp_path)
        assert [r["type"] for r in read_json(tmp_path / "doc_1.txt.json")] == [
            "person", "organization",
        ]
        assert len(read_json(tmp_path / "doc_2.pdf.json")) == 1

    def test_same_name_with_different_extensions_do_not_collide(self, tmp_path):
        save_raw_extractions([person("doc_14.pdf"), person("doc_14.txt")], tmp_path)
        assert files_in(tmp_path) == ["doc_14.pdf.json", "doc_14.txt.json"]

    def test_records_are_saved_exactly_as_given(self, tmp_path):
        records = [person("doc_1.txt"), organization("doc_1.txt")]
        save_raw_extractions(records, tmp_path)
        assert read_json(tmp_path / "doc_1.txt.json") == records  # null, nested, lists

    def test_order_of_records_is_preserved(self, tmp_path):
        records = [person("d.txt", name=f"نام {i}", position=i) for i in (5, 1, 9, 3)]
        save_raw_extractions(records, tmp_path)
        saved = read_json(tmp_path / "d.txt.json")
        assert [r["name"]["position"] for r in saved] == [5, 1, 9, 3]

    def test_file_is_utf8_with_readable_persian_and_unix_newlines(self, tmp_path):
        save_raw_extractions([person("d.txt")], tmp_path)
        raw = (tmp_path / "d.txt.json").read_bytes()
        assert "علی رضایی".encode("utf-8") in raw  # not escaped as \uXXXX
        assert b"\\u" not in raw
        assert b"\r" not in raw
        assert raw.endswith(b"\n")

    def test_output_folder_is_created_when_missing(self, tmp_path):
        folder = tmp_path / "data" / "raw_extractions"
        save_raw_extractions([person("d.txt")], folder)
        assert files_in(folder) == ["d.txt.json"]

    def test_string_paths_and_generators_are_accepted(self, tmp_path):
        records = (r for r in [person("d.txt")])
        paths = save_raw_extractions(records, str(tmp_path))
        assert paths == [tmp_path / "d.txt.json"]

    def test_default_folder_is_the_raw_extractions_folder(self):
        assert str(DEFAULT_OUTPUT_DIR).endswith("raw_extractions")


# ---------- documents without records ----------

class TestDocumentsWithoutRecords:
    def test_listed_document_without_records_gets_an_empty_list(self, tmp_path):
        save_raw_extractions([person("a.txt")], tmp_path, documents=["a.txt", "b.txt"])
        assert read_json(tmp_path / "b.txt.json") == []

    def test_unlisted_document_without_records_gets_no_file(self, tmp_path):
        save_raw_extractions([person("a.txt")], tmp_path)
        assert files_in(tmp_path) == ["a.txt.json"]

    def test_old_result_is_replaced_by_an_empty_list(self, tmp_path):
        save_raw_extractions([person("a.txt")], tmp_path, documents=["a.txt"])
        save_raw_extractions([], tmp_path, documents=["a.txt"])
        assert read_json(tmp_path / "a.txt.json") == []

    def test_no_records_and_no_documents_writes_nothing(self, tmp_path):
        assert save_raw_extractions([], tmp_path) == []
        assert files_in(tmp_path) == []


# ---------- idempotency ----------

class TestIdempotency:
    def test_running_twice_gives_identical_files(self, tmp_path):
        records = [person("a.txt"), organization("a.txt"), person("b.pdf")]
        save_raw_extractions(records, tmp_path, documents=["a.txt", "b.pdf"])
        first = {name: (tmp_path / name).read_bytes() for name in files_in(tmp_path)}

        save_raw_extractions(records, tmp_path, documents=["a.txt", "b.pdf"])
        second = {name: (tmp_path / name).read_bytes() for name in files_in(tmp_path)}

        assert first == second  # same files, same bytes: nothing was appended
        assert len(read_json(tmp_path / "a.txt.json")) == 2

    def test_unchanged_file_is_not_rewritten(self, tmp_path):
        save_raw_extractions([person("a.txt")], tmp_path)
        before = (tmp_path / "a.txt.json").stat().st_mtime_ns
        save_raw_extractions([person("a.txt")], tmp_path)
        assert (tmp_path / "a.txt.json").stat().st_mtime_ns == before

    def test_changed_records_replace_the_old_content(self, tmp_path):
        save_raw_extractions([person("a.txt", name="نام قدیمی")], tmp_path)
        save_raw_extractions([person("a.txt", name="نام جدید")], tmp_path)
        saved = read_json(tmp_path / "a.txt.json")
        assert [r["name"]["text"] for r in saved] == ["نام جدید"]

    def test_no_temporary_files_are_left_behind(self, tmp_path):
        save_raw_extractions([person("a.txt")], tmp_path)
        save_raw_extractions([person("a.txt", name="دیگری")], tmp_path)
        assert files_in(tmp_path) == ["a.txt.json"]


# ---------- invalid input and failures ----------

class TestFailures:
    @pytest.mark.parametrize(
        "bad",
        [
            "not a dict",
            {"type": "person"},          # no "doc"
            {"doc": 14, "type": "person"},  # "doc" is not a string
            {"doc": None},
        ],
    )
    def test_invalid_record_is_rejected_and_nothing_is_written(self, tmp_path, bad):
        folder = tmp_path / "raw"
        with pytest.raises(ValueError):
            save_raw_extractions([person("a.txt"), bad], folder)
        assert not folder.exists()

    def test_failed_replace_keeps_the_old_file_and_removes_the_temp_file(
        self, tmp_path, monkeypatch
    ):
        save_raw_extractions([person("a.txt", name="نام قدیمی")], tmp_path)

        def broken_replace(source, target):
            raise OSError("disk full")

        monkeypatch.setattr(services.raw_storage.os, "replace", broken_replace)
        with pytest.raises(OSError):
            save_raw_extractions([person("a.txt", name="نام جدید")], tmp_path)
        monkeypatch.undo()

        assert files_in(tmp_path) == ["a.txt.json"]  # no leftover *.tmp
        saved = read_json(tmp_path / "a.txt.json")
        assert [r["name"]["text"] for r in saved] == ["نام قدیمی"]  # old data is intact

    def test_output_folder_that_is_a_file_raises(self, tmp_path):
        blocker = tmp_path / "raw"
        blocker.write_text("x", encoding="utf-8")
        with pytest.raises(OSError):
            save_raw_extractions([person("a.txt")], blocker)