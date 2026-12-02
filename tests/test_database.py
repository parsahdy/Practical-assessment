"""Tests for database_builder.py: schema, cleaning, merging, relations, idempotency."""
import json
import sqlite3

import pytest

from services.database_builder import (
    _clean_date, _clean_role, _name_key, _organization_id, _person_id, build_database,
)

TABLES = [
    "documents", "persons", "organizations", "organization_names",
    "person_organization_relationships", "organization_organization_relationships",
]

SPELLING_1 = "شرکت تأمین سرمايه کاردان"   # Arabic yeh, hamza
SPELLING_2 = "شرکت تامین سرمایه کاردان"  # the cleaned form


# ---------- helpers ----------

def value(text, position=0):
    return {"text": text, "position": position}


def person(doc, name, role="مدیرعامل", org="شرکت نمونه", national_id=None,
           date=None, represented=None, position=10):
    return {
        "doc": doc, "type": "person",
        "name": value(name, position),
        "national_id": value(national_id, position + 30) if national_id else None,
        "role": value(role, position + 60) if role else None,
        "appointment_date": value(date, position + 90) if date else None,
        "organization": value(org, 3) if org else None,
        "represented_organization": value(represented, 5) if represented else None,
        "multi_company_executive": None,
        "over_three_companies_non_executive": None,
    }


def organization(doc, name, national_id=None, registration_number=None,
                 industry_code=None, stock_symbol=None, shareholders=(), position=3):
    def optional(text):
        return value(text, position + 20) if text else None

    return {
        "doc": doc, "type": "organization",
        "name": value(name, position),
        "registration_number": optional(registration_number),
        "national_id": optional(national_id),
        "industry_code": optional(industry_code),
        "stock_symbol": optional(stock_symbol),
        "shareholders": [value(text, pos) for text, pos in shareholders],
    }


def write_raw(tmp_path, files):
    raw = tmp_path / "raw"
    raw.mkdir(exist_ok=True)
    for doc, records in files.items():
        content = json.dumps(records, ensure_ascii=False)
        (raw / f"{doc}.json").write_text(content, encoding="utf-8")
    return raw


def build(tmp_path, files):
    raw = write_raw(tmp_path, files)
    db = tmp_path / "out" / "entities.db"
    return build_database(raw, db), db


def query(db, sql, params=()):
    connection = sqlite3.connect(db)
    try:
        return connection.execute(sql, params).fetchall()
    finally:
        connection.close()


def connect(db):
    connection = sqlite3.connect(db)
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def dump(db):
    return {t: query(db, f"SELECT * FROM {t} ORDER BY rowid") for t in TABLES}


def sample_files():
    """One company with a shareholder, and its manager."""
    return {
        "doc_1.txt": [
            organization("doc_1.txt", "شرکت ب", national_id="10101972093",
                         shareholders=[("شرکت الف", 200)]),
            person("doc_1.txt", "علی رضایی", national_id="0012345678",
                   org="شرکت ب", date="1402/02/14"),
        ]
    }


# ---------- schema ----------

class TestSchema:
    def test_all_tables_exist(self, tmp_path):
        _, db = build(tmp_path, sample_files())
        names = {r[0] for r in query(db, "SELECT name FROM sqlite_master WHERE type='table'")}
        assert set(TABLES) <= names

    @pytest.mark.parametrize(
        ("table", "columns"),
        [
            ("documents", ["document_id", "file_name", "file_type"]),
            ("persons", ["person_id", "full_name", "national_id"]),
            ("organizations", [
                "organization_id", "name", "registration_number", "industry_code",
                "national_identifier", "stock_symbol",
            ]),
            ("organization_names", ["organization_id", "name"]),
            ("person_organization_relationships", [
                "relationship_id", "person_id", "organization_id", "role",
                "appointed_date", "represented_organization_id",
                "source_document_id", "source_position",
            ]),
            ("organization_organization_relationships", [
                "relationship_id", "shareholder_organization_id",
                "investee_organization_id", "relationship_type",
                "source_document_id", "source_position",
            ]),
        ],
    )
    def test_columns(self, tmp_path, table, columns):
        _, db = build(tmp_path, sample_files())
        assert [r[1] for r in query(db, f"PRAGMA table_info({table})")] == columns

    @pytest.mark.parametrize(
        ("table", "column", "not_null"),
        [
            ("persons", "full_name", 1), ("persons", "national_id", 0),
            ("organizations", "name", 1), ("organizations", "national_identifier", 0),
            ("documents", "file_name", 1), ("documents", "file_type", 1),
            ("person_organization_relationships", "person_id", 1),
            ("person_organization_relationships", "organization_id", 1),
            ("person_organization_relationships", "role", 1),
            ("person_organization_relationships", "appointed_date", 0),
            ("person_organization_relationships", "represented_organization_id", 0),
            ("person_organization_relationships", "source_document_id", 1),
            ("person_organization_relationships", "source_position", 0),
            ("organization_organization_relationships", "shareholder_organization_id", 1),
            ("organization_organization_relationships", "investee_organization_id", 1),
            ("organization_organization_relationships", "relationship_type", 1),
            ("organization_organization_relationships", "source_document_id", 1),
        ],
    )
    def test_nullability(self, tmp_path, table, column, not_null):
        _, db = build(tmp_path, sample_files())
        info = {r[1]: r[3] for r in query(db, f"PRAGMA table_info({table})")}
        assert info[column] == not_null

    def test_foreign_keys_are_consistent(self, tmp_path):
        _, db = build(tmp_path, sample_files())
        assert query(db, "PRAGMA foreign_key_check") == []


class TestConstraints:
    @pytest.fixture
    def db(self, tmp_path):
        return build(tmp_path, sample_files())[1]

    @pytest.mark.parametrize(
        "statement",
        [
            # duplicate national code / national ID
            "INSERT INTO persons VALUES (99, 'x', '0012345678')",
            "INSERT INTO organizations VALUES (99, 'x', NULL, NULL, '10101972093', NULL)",
            # unknown person
            "INSERT INTO person_organization_relationships "
            "VALUES (99, 999, 1, 'عضو', NULL, NULL, 1, NULL)",
            # role is mandatory
            "INSERT INTO person_organization_relationships "
            "VALUES (99, 1, 1, NULL, NULL, NULL, 1, NULL)",
            # the same relation again (person, organization, role, document)
            "INSERT INTO person_organization_relationships "
            "VALUES (99, 1, 1, 'مدیرعامل', NULL, NULL, 1, NULL)",
            # a company cannot be its own shareholder
            "INSERT INTO organization_organization_relationships "
            "VALUES (99, 1, 1, 'shareholder', 1, NULL)",
            # the same shareholder relation again
            "INSERT INTO organization_organization_relationships "
            "VALUES (99, 2, 1, 'shareholder', 1, NULL)",
        ],
    )
    def test_invalid_rows_are_rejected(self, db, statement):
        connection = connect(db)
        try:
            with pytest.raises(sqlite3.IntegrityError):
                connection.execute(statement)
        finally:
            connection.close()


# ---------- documents ----------

class TestDocuments:
    def test_documents_in_natural_order_with_file_type(self, tmp_path):
        files = {"doc_10.docx": [], "doc_2.pdf": [], "doc_1.txt": []}
        summary, db = build(tmp_path, files)
        assert query(db, "SELECT * FROM documents ORDER BY document_id") == [
            (1, "doc_1.txt", "txt"), (2, "doc_2.pdf", "pdf"), (3, "doc_10.docx", "docx"),
        ]
        assert summary["documents"] == 3

    def test_document_without_an_extension_has_an_unknown_type(self, tmp_path):
        _, db = build(tmp_path, {"report": []})
        assert query(db, "SELECT file_name, file_type FROM documents") == [
            ("report", "unknown"),
        ]


# ---------- persons ----------

class TestPersons:
    def test_same_national_code_merges_different_spellings(self, tmp_path):
        files = {
            "doc_1.txt": [person("doc_1.txt", "علي رضايي", national_id="0012345678")],
            "doc_2.txt": [person("doc_2.txt", "علی رضایی", national_id="0012345678")],
        }
        _, db = build(tmp_path, files)
        assert query(db, "SELECT * FROM persons") == [(1, "علی رضایی", "0012345678")]

    def test_people_without_a_code_are_merged_by_normalized_name(self, tmp_path):
        files = {
            "doc_1.txt": [person("doc_1.txt", "سارا احمدی")],
            "doc_2.txt": [person("doc_2.txt", "سارا  احمدي")],
        }
        _, db = build(tmp_path, files)
        assert query(db, "SELECT full_name, national_id FROM persons") == [
            ("سارا احمدی", None),
        ]

    def test_person_without_a_code_joins_the_one_with_a_code(self, tmp_path):
        files = {
            "doc_1.txt": [
                person("doc_1.txt", "سارا احمدی"),
                person("doc_1.txt", "سارا احمدی", national_id="0023456789"),
            ]
        }
        _, db = build(tmp_path, files)
        assert query(db, "SELECT full_name, national_id FROM persons") == [
            ("سارا احمدی", "0023456789"),
        ]

    def test_same_name_with_different_codes_stays_separate(self, tmp_path):
        files = {
            "doc_1.txt": [
                person("doc_1.txt", "علی رضایی", national_id="0012345678"),
                person("doc_1.txt", "علی رضایی", national_id="0023456789"),
            ]
        }
        _, db = build(tmp_path, files)
        assert query(db, "SELECT national_id FROM persons ORDER BY person_id") == [
            ("0012345678",), ("0023456789",),
        ]

    @pytest.mark.parametrize(
        ("written", "stored"),
        [
            ("0012345678", "0012345678"),
            ("۰۰۱۲۳۴۵۶۷۸", "0012345678"),   # Persian digits
            ("12345678", "0012345678"),        # lost leading zeros
            ("123", None),                     # invalid: the person is still kept
        ],
    )
    def test_national_code_cleaning(self, tmp_path, written, stored):
        _, db = build(tmp_path, {"doc_1.txt": [person("doc_1.txt", "علی رضایی", national_id=written)]})
        assert query(db, "SELECT national_id FROM persons") == [(stored,)]

    def test_record_without_a_name_is_ignored(self, tmp_path):
        nameless = person("doc_1.txt", "x")
        nameless["name"] = None
        summary, _ = build(tmp_path, {"doc_1.txt": [nameless]})
        assert summary["persons"] == 0


# ---------- organizations ----------

class TestOrganizations:
    def test_one_row_per_national_id_and_every_spelling_is_kept(self, tmp_path):
        files = {
            "doc_1.pdf": [organization("doc_1.pdf", SPELLING_1, national_id="10380485509")],
            "doc_2.pdf": [organization("doc_2.pdf", SPELLING_2, national_id="10380485509")],
        }
        _, db = build(tmp_path, files)
        assert query(db, "SELECT name, national_identifier FROM organizations") == [
            (SPELLING_2, "10380485509"),
        ]
        aliases = {r[0] for r in query(db, "SELECT name FROM organization_names")}
        assert aliases == {SPELLING_1, SPELLING_2}

    def test_record_without_an_id_joins_the_one_with_an_id_by_name(self, tmp_path):
        files = {
            "doc_1.pdf": [organization("doc_1.pdf", "شرکت نمونه", registration_number="33371")],
            "doc_2.pdf": [organization(
                "doc_2.pdf", "شرکت نمونه", national_id="10380485509",
                industry_code="4711", stock_symbol="نمونه",
            )],
        }
        _, db = build(tmp_path, files)
        assert query(db, "SELECT * FROM organizations") == [
            (1, "شرکت نمونه", "33371", "4711", "10380485509", "نمونه"),
        ]

    def test_same_name_with_different_ids_stays_separate(self, tmp_path):
        files = {
            "doc_1.pdf": [
                organization("doc_1.pdf", "شرکت نمونه", national_id="10380485509"),
                organization("doc_1.pdf", "شرکت نمونه", national_id="10101972093"),
            ]
        }
        summary, _ = build(tmp_path, files)
        assert summary["organizations"] == 2

    def test_invalid_national_id_is_not_stored(self, tmp_path):
        files = {"doc_1.pdf": [organization("doc_1.pdf", "شرکت نمونه", national_id="1234567890")]}
        _, db = build(tmp_path, files)
        assert query(db, "SELECT national_identifier FROM organizations") == [(None,)]

    def test_conflicting_values_keep_the_first_and_are_reported(self, tmp_path):
        files = {
            "doc_1.pdf": [organization("doc_1.pdf", "شرکت نمونه",
                                       national_id="10380485509", registration_number="111")],
            "doc_2.pdf": [organization("doc_2.pdf", "شرکت نمونه",
                                       national_id="10380485509", registration_number="222")],
        }
        summary, db = build(tmp_path, files)
        assert query(db, "SELECT registration_number FROM organizations") == [("111",)]
        assert summary["conflicts"] == [{
            "organization": "شرکت نمونه", "field": "registration_number",
            "kept": "111", "ignored": "222",
        }]


# ---------- person -> organization relationships ----------

RELATIONS_SQL = """
SELECT p.full_name, o.name, r.role, r.appointed_date,
       r.represented_organization_id, d.file_name, r.source_position
FROM person_organization_relationships r
JOIN persons p USING (person_id)
JOIN organizations o ON o.organization_id = r.organization_id
JOIN documents d ON d.document_id = r.source_document_id
ORDER BY r.relationship_id
"""


class TestPersonRelationships:
    def test_person_role_organization_date_and_source(self, tmp_path):
        files = {"doc_1.txt": [person("doc_1.txt", "علی رضایی", date="۱۴۰۲/۰۲/۱۴", position=10)]}
        _, db = build(tmp_path, files)
        assert query(db, RELATIONS_SQL) == [
            ("علی رضایی", "شرکت نمونه", "مدیرعامل", "1402/02/14", None, "doc_1.txt", 10),
        ]

    def test_represented_organization(self, tmp_path):
        files = {"doc_1.txt": [person("doc_1.txt", "علی رضایی", represented="بانک سامان")]}
        _, db = build(tmp_path, files)
        assert query(db, """
            SELECT o.name, rep.name
            FROM person_organization_relationships r
            JOIN organizations o ON o.organization_id = r.organization_id
            JOIN organizations rep ON rep.organization_id = r.represented_organization_id
        """) == [("شرکت نمونه", "بانک سامان")]

    def test_roles_are_unified(self, tmp_path):
        files = {"doc_1.txt": [
            person("doc_1.txt", "علی رضایی", role="رییس هیئت مدیره"),
            person("doc_1.txt", "سارا احمدی", role="عضو هیات مدیره"),
        ]}
        _, db = build(tmp_path, files)
        roles = sorted(r[0] for r in query(db, "SELECT role FROM person_organization_relationships"))
        assert roles == ["رئیس هیئت مدیره", "عضو هیئت مدیره"]

    def test_person_without_role_or_organization_is_skipped_and_reported(self, tmp_path):
        files = {"doc_1.txt": [
            person("doc_1.txt", "علی رضایی", role=None),
            person("doc_1.txt", "سارا احمدی", org=None),
            person("doc_1.txt", "رضا کریمی"),
        ]}
        summary, db = build(tmp_path, files)
        assert summary["persons"] == 3  # all of them are still people
        assert summary["person_organization_relationships"] == 1
        assert sorted(s["reason"] for s in summary["skipped_person_records"]) == [
            "no_organization", "no_role",
        ]

    def test_duplicate_relation_in_one_document_is_stored_once(self, tmp_path):
        files = {"doc_1.txt": [
            person("doc_1.txt", "علی رضایی", date=None),
            person("doc_1.txt", "علی رضایی", date="1402/02/14"),
        ]}
        _, db = build(tmp_path, files)
        rows = query(db, RELATIONS_SQL)
        assert len(rows) == 1
        assert rows[0][3] == "1402/02/14"  # the first known date is kept

    def test_same_relation_in_two_documents_gives_two_rows(self, tmp_path):
        files = {
            "doc_1.txt": [person("doc_1.txt", "علی رضایی")],
            "doc_2.txt": [person("doc_2.txt", "علی رضایی")],
        }
        summary, db = build(tmp_path, files)
        assert summary["persons"] == 1 and summary["organizations"] == 1
        assert query(db, "SELECT source_document_id FROM person_organization_relationships "
                         "ORDER BY relationship_id") == [(1,), (2,)]

    def test_people_in_more_than_one_organization_is_one_select(self, tmp_path):
        files = {
            "doc_1.txt": [
                person("doc_1.txt", "علی رضایی", org="شرکت الف"),
                person("doc_1.txt", "سارا احمدی", org="شرکت الف"),
            ],
            "doc_2.txt": [person("doc_2.txt", "علی رضایی", org="شرکت ب")],
        }
        _, db = build(tmp_path, files)
        assert query(db, """
            SELECT p.full_name, COUNT(DISTINCT r.organization_id)
            FROM persons p
            JOIN person_organization_relationships r USING (person_id)
            GROUP BY p.person_id
            HAVING COUNT(DISTINCT r.organization_id) > 1
        """) == [("علی رضایی", 2)]


# ---------- organization -> organization relationships ----------

SHAREHOLDERS_SQL = """
SELECT s.name, i.name, r.relationship_type, d.file_name, r.source_position
FROM organization_organization_relationships r
JOIN organizations s ON s.organization_id = r.shareholder_organization_id
JOIN organizations i ON i.organization_id = r.investee_organization_id
JOIN documents d ON d.document_id = r.source_document_id
ORDER BY r.relationship_id
"""


class TestShareholders:
    def test_shareholder_relation(self, tmp_path):
        files = {"doc_1.txt": [organization("doc_1.txt", "شرکت ب", shareholders=[("شرکت الف", 200)])]}
        summary, db = build(tmp_path, files)
        assert summary["organizations"] == 2
        assert query(db, SHAREHOLDERS_SQL) == [
            ("شرکت الف", "شرکت ب", "shareholder", "doc_1.txt", 200),
        ]

    def test_repeated_relation_in_one_document_is_stored_once(self, tmp_path):
        files = {"doc_1.txt": [
            organization("doc_1.txt", "شرکت ب", shareholders=[("شرکت الف", 200)]),
            organization("doc_1.txt", "شرکت ب", shareholders=[("شرکت الف", 300)]),
        ]}
        summary, _ = build(tmp_path, files)
        assert summary["organization_organization_relationships"] == 1

    def test_same_relation_in_two_documents_gives_two_rows(self, tmp_path):
        files = {
            "doc_1.txt": [organization("doc_1.txt", "شرکت ب", shareholders=[("شرکت الف", 1)])],
            "doc_2.txt": [organization("doc_2.txt", "شرکت ب", shareholders=[("شرکت الف", 2)])],
        }
        _, db = build(tmp_path, files)
        assert [r[3] for r in query(db, SHAREHOLDERS_SQL)] == ["doc_1.txt", "doc_2.txt"]

    def test_company_is_never_its_own_shareholder(self, tmp_path):
        files = {"doc_1.txt": [organization("doc_1.txt", "شرکت ب", shareholders=[("شرکت  ب", 1)])]}
        summary, _ = build(tmp_path, files)
        assert summary["organization_organization_relationships"] == 0

    def test_shareholder_is_matched_with_its_own_record(self, tmp_path):
        files = {"doc_1.txt": [
            organization("doc_1.txt", "شرکت الف", national_id="10101972093"),
            organization("doc_1.txt", "شرکت ب", shareholders=[("شرکت  الف", 50)]),
        ]}
        summary, db = build(tmp_path, files)
        assert summary["organizations"] == 2  # the spelling with a double space is the same company
        assert query(db, SHAREHOLDERS_SQL) == [
            ("شرکت الف", "شرکت ب", "shareholder", "doc_1.txt", 50),
        ]

    def test_missing_position_is_stored_as_null(self, tmp_path):
        files = {"doc_1.txt": [organization("doc_1.txt", "شرکت ب", shareholders=[("شرکت الف", None)])]}
        _, db = build(tmp_path, files)
        assert query(db, SHAREHOLDERS_SQL)[0][4] is None


# ---------- idempotency and the raw layer ----------

class TestIdempotency:
    def test_building_twice_gives_identical_tables(self, tmp_path):
        first_summary, db = build(tmp_path, sample_files())
        first = dump(db)
        second_summary = build_database(tmp_path / "raw", db)
        assert dump(db) == first
        assert second_summary == first_summary

    def test_counts_do_not_grow_on_repeated_runs(self, tmp_path):
        _, db = build(tmp_path, sample_files())
        for _ in range(3):
            summary = build_database(tmp_path / "raw", db)
        assert summary["persons"] == 1
        assert summary["organizations"] == 2
        assert summary["person_organization_relationships"] == 1
        assert summary["organization_organization_relationships"] == 1

    def test_changed_raw_data_replaces_the_old_rows(self, tmp_path):
        _, db = build(tmp_path, {"doc_1.txt": [person("doc_1.txt", "علی رضایی")]})
        write_raw(tmp_path, {"doc_1.txt": [person("doc_1.txt", "سارا احمدی")]})
        build_database(tmp_path / "raw", db)
        assert query(db, "SELECT person_id, full_name FROM persons") == [(1, "سارا احمدی")]

    def test_raw_files_are_not_modified(self, tmp_path):
        _, _ = build(tmp_path, sample_files())
        raw = tmp_path / "raw"
        before = {p.name: p.read_bytes() for p in raw.iterdir()}
        build_database(raw, tmp_path / "out" / "entities.db")
        assert {p.name: p.read_bytes() for p in raw.iterdir()} == before


# ---------- input problems ----------

class TestInput:
    def test_missing_raw_folder(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            build_database(tmp_path / "missing", tmp_path / "entities.db")

    def test_invalid_json_names_the_file_and_keeps_the_old_database(self, tmp_path):
        summary, db = build(tmp_path, sample_files())
        (tmp_path / "raw" / "doc_9.txt.json").write_text("{not json", encoding="utf-8")
        with pytest.raises(ValueError, match="doc_9.txt.json"):
            build_database(tmp_path / "raw", db)
        assert query(db, "SELECT COUNT(*) FROM persons") == [(summary["persons"],)]

    def test_a_file_that_is_not_a_list_is_rejected(self, tmp_path):
        raw = tmp_path / "raw"
        raw.mkdir()
        (raw / "doc_1.txt.json").write_text('{"a": 1}', encoding="utf-8")
        with pytest.raises(ValueError, match="list"):
            build_database(raw, tmp_path / "entities.db")

    def test_empty_folder_gives_empty_tables(self, tmp_path):
        raw = tmp_path / "raw"
        raw.mkdir()
        db = tmp_path / "entities.db"
        summary = build_database(raw, db)
        assert summary["documents"] == summary["persons"] == summary["organizations"] == 0
        assert query(db, "SELECT COUNT(*) FROM persons") == [(0,)]

    def test_unknown_record_types_and_non_dict_items_are_ignored(self, tmp_path):
        raw = tmp_path / "raw"
        raw.mkdir()
        items = [{"doc": "doc_1.txt", "type": "date", "name": value("x")}, "text", 5]
        (raw / "doc_1.txt.json").write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
        summary = build_database(raw, tmp_path / "entities.db")
        assert summary["persons"] == 0 and summary["organizations"] == 0
        assert summary["documents"] == 1


# ---------- cleaning functions ----------

class TestCleaning:
    @pytest.mark.parametrize(
        ("written", "expected"),
        [
            ("۱۴۰۲/۰۲/۱۴", "1402/02/14"),
            ("1402/2/4", "1402/02/04"),
            ("14/02/1402", "1402/02/14"),   # day/month/year order
            ("1402 / 02 / 14", "1402/02/14"),
            ("1402/02/30", "1402/02/30"),
            ("1402/13/01", None),
            ("1402/00/10", None),
            ("تاریخ نامعتبر", None),
            ("", None),
            (None, None),
        ],
    )
    def test_clean_date(self, written, expected):
        assert _clean_date(written) == expected

    @pytest.mark.parametrize(
        ("written", "expected"),
        [
            ("0012345678", "0012345678"),
            ("۰۰۱۲۳۴۵۶۷۸", "0012345678"),
            ("001-234567-8", "0012345678"),
            ("12345678", "0012345678"),
            ("123456789", "0123456789"),
            ("123", None),
            ("12345678901", None),
            (None, None),
        ],
    )
    def test_person_id(self, written, expected):
        assert _person_id(written) == expected

    @pytest.mark.parametrize(
        ("written", "expected"),
        [
            ("10380485509", "10380485509"),
            ("۱۰۳۸۰۴۸۵۵۰۹", "10380485509"),
            ("1234567890", None),
            (None, None),
        ],
    )
    def test_organization_id(self, written, expected):
        assert _organization_id(written) == expected

    @pytest.mark.parametrize(
        ("written", "expected"),
        [
            ("رییس هیئت مدیره", "رئیس هیئت مدیره"),
            ("عضو هیات مدیره", "عضو هیئت مدیره"),
            ("نائب رئیس", "نایب رئیس"),
            ("  مديرعامل  ", "مدیرعامل"),
            ("", None),
            (None, None),
        ],
    )
    def test_clean_role(self, written, expected):
        assert _clean_role(written) == expected

    def test_name_key_ignores_spelling_variants(self):
        assert _name_key(SPELLING_1) == _name_key(SPELLING_2)
        assert _name_key("علي  رضايي") == _name_key("علی رضایی")
        assert _name_key("ایران‌خودرو") == _name_key("ایران خودرو")  # half-space
        assert _name_key("ABC Co") == _name_key("abc co")

    def test_name_key_keeps_different_names_apart(self):
        assert _name_key("شرکت الف") != _name_key("شرکت ب")