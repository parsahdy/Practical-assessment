"""Tests for extractor.py: people, organizations, JSON format and value types."""
import json

import pytest

from services.entity_extractor import extract

DOC = "doc_14.pdf"

PERSON_KEYS = {
    "doc", "type", "name", "national_id", "role", "appointment_date",
    "organization", "represented_organization", "multi_company_executive",
    "over_three_companies_non_executive",
}
ORG_KEYS = {
    "doc", "type", "name", "registration_number", "national_id",
    "industry_code", "stock_symbol",
}

# ---------- samples ----------

PROSE_PERSON = (
    "آقاي علي رمضاني خوزستاني به شماره ملي 0064478319 "
    "به سمت مديرعامل و عضو اصلي هيئت مديره"
)
PROSE_ORG = (
    "آگهی تغییرات شرکت  نیرو گستران پارمیدا شرکت سهامی خاص "
    "به شماره ثبت 33371 و شناسه ملی 10380485509"
)
HEADLINE_ORG = (
    "موضوع: معرفی /تغییر در ترکیب اعضای هیئت مدیره/مدیر عامل "
    "شرکت تأمین سرمايه کاردان - نماد: تکاردان(تأمین سرمايه کاردان)"
)
ORG_WITH_ALL_FIELDS = (
    "شرکت نمونه پارس شماره ثبت 123 شناسه ملی 10380485509 کد صنعت 4711 نماد: نمونه"
)
ORG_AND_PERSON = (
    "آگهی تغییرات شرکت نیرو گستران پارمیدا شرکت سهامی خاص "
    "به شماره ثبت 33371 و شناسه ملی 10380485509 "
    "آقای علی رضایی به شماره ملی 0012345678 به سمت مدیرعامل انتخاب شد"
)
PERSON_WITH_DATE = (
    "بر اساس صورتجلسه هیئت مدیره مورخ ۱۴۰۲/۰۲/۱۴ "
    "آقای علی رضایی به سمت رئیس هیئت مدیره منصوب شد"
)
PERSON_WITH_REPRESENTED = (
    "آقای علی رضایی به نمایندگی از بانک سامان به سمت عضو هیئت مدیره"
)
TWO_PEOPLE = (
    "آقای علی رضایی به شماره ملی 0012345678 به سمت مدیرعامل و "
    "خانم سارا احمدی به شماره ملی 0023456789 به سمت عضو هیئت مدیره"
)

HEADER = [
    "نام عضو حقیقی یا حقوقی جدید", "شمارۀ ثبت / کد ملی",
    "نام نماینده جدید عضو حقوقی", "کد ملی", "سمت",
    "آیا در بیش از یک شرکت عضو موظف می باشد؟",
    "آیا در بیش از 3 شرکت عضو غیر موظف می باشد؟",
]
ROW_LEGAL = ["بانک سامان", "10101972093", "مهدی کرباسیان", "0440280011",
             "رئیس هیئت مدیره", "خیر", "خیر"]
ROW_NATURAL = ["علی رضایی", "0012345678", "فاقد نماینده", "",
               "عضو هیئت مدیره", "بله", "خیر"]
ORG_HEADER = ["نام شرکت", "شماره ثبت", "شناسه ملی", "کد صنعت", "نماد"]
ORG_ROW = ["شرکت نمونه پارس", "123", "10380485509", "4711", "نمونه"]


def make_tables(*grids):
    """Build (text, tables) the same way the parser does: tab and newline."""
    parts, tables, position = [], [], 0
    for grid in grids:
        rows = []
        for row in grid:
            spans = []
            for number, value in enumerate(row):
                if number:
                    parts.append("\t")
                    position += 1
                parts.append(value)
                spans.append((position, position + len(value)))
                position += len(value)
            parts.append("\n")
            position += 1
            rows.append(tuple(spans))
        tables.append(tuple(rows))
    return "".join(parts), tuple(tables)


def run(text, tables=()):
    return extract(DOC, text, tables)


def of_type(records, kind):
    return [r for r in records if r["type"] == kind]


def person_named(records, name):
    (found,) = [r for r in of_type(records, "person") if r["name"]["text"] == name]
    return found


def org_named(records, name):
    (found,) = [r for r in of_type(records, "organization") if r["name"]["text"] == name]
    return found


# ---------- format checks shared by all samples ----------

def assert_valid_value(value):
    if value is None:
        return
    assert isinstance(value, dict)
    assert set(value) == {"text", "position"}
    assert isinstance(value["text"], str) and value["text"]
    assert type(value["position"]) is int and value["position"] >= 0


def assert_verbatim(text, records):
    """Every value must be a literal slice of the original text."""
    for record in records:
        for value in record.values():
            if isinstance(value, dict):
                start = value["position"]
                assert text[start:start + len(value["text"])] == value["text"]


def assert_valid_records(records):
    for record in records:
        assert record["doc"] == DOC
        assert record["type"] in {"person", "organization"}
        expected = PERSON_KEYS if record["type"] == "person" else ORG_KEYS
        assert set(record) - {"source_column"} == expected
        for key, value in record.items():
            if key not in {"doc", "type", "source_column"}:
                assert_valid_value(value)
        assert record["name"] is not None  # a record without a name is useless
    assert json.loads(json.dumps(records, ensure_ascii=False)) == records


def table_case(*grids):
    return make_tables(*grids)


CASES = {
    "prose_person": (PROSE_PERSON, ()),
    "prose_org": (PROSE_ORG, ()),
    "headline_org": (HEADLINE_ORG, ()),
    "org_all_fields": (ORG_WITH_ALL_FIELDS, ()),
    "org_and_person": (ORG_AND_PERSON, ()),
    "person_with_date": (PERSON_WITH_DATE, ()),
    "person_with_represented": (PERSON_WITH_REPRESENTED, ()),
    "two_people": (TWO_PEOPLE, ()),
    "people_table": table_case([HEADER, ROW_LEGAL, ROW_NATURAL]),
    "org_table": table_case([ORG_HEADER, ORG_ROW]),
    "continued_table": table_case([HEADER, ROW_LEGAL], [ROW_NATURAL]),
}


@pytest.mark.parametrize("case", CASES)
class TestFormat:
    def test_records_are_valid_json_with_expected_fields(self, case):
        records, _ = run(*CASES[case])
        assert records, "the sample must produce records"
        assert_valid_records(records)

    def test_values_are_verbatim_slices_of_the_text(self, case):
        text, tables = CASES[case]
        records, _ = run(text, tables)
        assert_verbatim(text, records)

    def test_extraction_is_deterministic(self, case):
        first = run(*CASES[case])
        second = run(*CASES[case])
        assert first == second
        assert json.dumps(first, ensure_ascii=False) == json.dumps(second, ensure_ascii=False)


# ---------- persons in running text ----------

class TestPersonInText:
    def test_national_id_and_role_belong_to_the_same_person(self):
        records, unresolved = run(PROSE_PERSON)
        assert unresolved == []
        assert len(records) == 1
        person = records[0]
        assert person["type"] == "person"
        assert person["name"]["text"] == "علي رمضاني خوزستاني"  # original spelling
        assert person["national_id"]["text"] == "0064478319"
        assert person["role"]["text"] == "مديرعامل و عضو اصلي هيئت مديره"
        assert person["organization"] is None
        assert person["represented_organization"] is None
        assert person["appointment_date"] is None

    def test_two_people_do_not_mix_their_data(self):
        records, _ = run(TWO_PEOPLE)
        assert len(of_type(records, "person")) == 2
        first = person_named(records, "علی رضایی")
        second = person_named(records, "سارا احمدی")
        assert first["national_id"]["text"] == "0012345678"
        assert first["role"]["text"] == "مدیرعامل"
        assert second["national_id"]["text"] == "0023456789"
        assert second["role"]["text"] == "عضو هیئت مدیره"

    def test_persian_digits_are_kept_as_written(self):
        text = "آقای علی رضایی به شماره ملی ۰۰۶۴۴۷۸۳۱۹ به سمت مدیرعامل"
        (person,) = run(text)[0]
        assert person["national_id"]["text"] == "۰۰۶۴۴۷۸۳۱۹"

    def test_appointment_date_comes_from_the_meeting_sentence(self):
        records, _ = run(PERSON_WITH_DATE)
        (person,) = records
        assert person["role"]["text"] == "رئیس هیئت مدیره"
        assert person["appointment_date"]["text"] == "۱۴۰۲/۰۲/۱۴"

    def test_represented_organization(self):
        records, _ = run(PERSON_WITH_REPRESENTED)
        person = person_named(records, "علی رضایی")
        assert person["represented_organization"]["text"] == "بانک سامان"
        assert person["role"]["text"] == "عضو هیئت مدیره"
        assert person["organization"] != person["represented_organization"]

    def test_title_without_a_name_is_reported_as_unresolved(self):
        records, unresolved = run("آقای .")
        assert records == []
        assert len(unresolved) == 1
        assert unresolved[0]["doc"] == DOC
        assert unresolved[0]["reason"] == "name_not_found"
        assert unresolved[0]["snippet"]["position"] == 0


# ---------- organizations in running text ----------

class TestOrganizationInText:
    def test_name_registration_number_and_national_id(self):
        records, _ = run(PROSE_ORG)
        assert len(records) == 1  # "شرکت سهامی خاص" is a company type, not a name
        org = records[0]
        assert org["type"] == "organization"
        assert " ".join(org["name"]["text"].split()) == "شرکت نیرو گستران پارمیدا"
        assert org["registration_number"]["text"] == "33371"
        assert org["national_id"]["text"] == "10380485509"
        assert org["industry_code"] is None
        assert org["stock_symbol"] is None

    def test_original_whitespace_is_not_collapsed(self):
        (org,) = run(PROSE_ORG)[0]
        assert org["name"]["text"] == "شرکت  نیرو گستران پارمیدا"  # two spaces, as written

    def test_stock_symbol_from_headline(self):
        records, _ = run(HEADLINE_ORG)
        assert len(records) == 1
        org = records[0]
        assert org["name"]["text"] == "شرکت تأمین سرمايه کاردان"
        assert org["stock_symbol"]["text"] == "تکاردان"

    def test_all_organization_fields(self):
        (org,) = run(ORG_WITH_ALL_FIELDS)[0]
        assert org["name"]["text"] == "شرکت نمونه پارس"
        assert org["registration_number"]["text"] == "123"
        assert org["national_id"]["text"] == "10380485509"
        assert org["industry_code"]["text"] == "4711"
        assert org["stock_symbol"]["text"] == "نمونه"

    def test_person_gets_the_company_where_the_role_is_held(self):
        records, _ = run(ORG_AND_PERSON)
        org = org_named(records, "شرکت نیرو گستران پارمیدا")
        person = person_named(records, "علی رضایی")
        assert person["organization"] == org["name"]
        assert person["role"]["text"] == "مدیرعامل"
        assert person["national_id"]["text"] == "0012345678"


# ---------- tables ----------

class TestTables:
    def test_legal_member_with_representative(self):
        records, _ = run(*make_tables([HEADER, ROW_LEGAL, ROW_NATURAL]))
        person = person_named(records, "مهدی کرباسیان")
        assert person["national_id"]["text"] == "0440280011"
        assert person["role"]["text"] == "رئیس هیئت مدیره"
        assert person["multi_company_executive"]["text"] == "خیر"
        assert person["over_three_companies_non_executive"]["text"] == "خیر"
        assert person["represented_organization"]["text"] == "بانک سامان"
        assert person["organization"] is None
        assert person["source_column"] == "representative"

    def test_legal_member_becomes_an_organization(self):
        records, _ = run(*make_tables([HEADER, ROW_LEGAL, ROW_NATURAL]))
        org = org_named(records, "بانک سامان")
        assert org["national_id"]["text"] == "10101972093"  # 11 digits
        assert org["registration_number"] is None

    def test_natural_member_without_representative(self):
        records, _ = run(*make_tables([HEADER, ROW_LEGAL, ROW_NATURAL]))
        person = person_named(records, "علی رضایی")
        assert person["national_id"]["text"] == "0012345678"  # 10 digits
        assert person["role"]["text"] == "عضو هیئت مدیره"
        assert person["multi_company_executive"]["text"] == "بله"
        assert person["represented_organization"] is None
        assert person["source_column"] == "member"

    def test_placeholder_text_is_not_a_person(self):
        records, _ = run(*make_tables([HEADER, ROW_LEGAL, ROW_NATURAL]))
        names = [r["name"]["text"] for r in records]
        assert "فاقد نماینده" not in names

    def test_header_row_is_not_a_record(self):
        records, _ = run(*make_tables([HEADER, ROW_LEGAL, ROW_NATURAL]))
        assert len(records) == 3  # one organization and two people
        assert len(of_type(records, "person")) == 2
        assert len(of_type(records, "organization")) == 1

    def test_organization_table(self):
        records, _ = run(*make_tables([ORG_HEADER, ORG_ROW]))
        assert len(records) == 1
        org = records[0]
        assert org["name"]["text"] == "شرکت نمونه پارس"
        assert org["registration_number"]["text"] == "123"
        assert org["national_id"]["text"] == "10380485509"
        assert org["industry_code"]["text"] == "4711"
        assert org["stock_symbol"]["text"] == "نمونه"

    def test_table_continued_on_the_next_page_reuses_the_header(self):
        records, _ = run(*make_tables([HEADER, ROW_LEGAL], [ROW_NATURAL]))
        assert {r["name"]["text"] for r in of_type(records, "person")} == {
            "مهدی کرباسیان", "علی رضایی",
        }

    def test_text_around_a_table_is_still_extracted(self):
        table_text, tables = make_tables([HEADER, ROW_LEGAL])
        text = "آقای علی رضایی به شماره ملی 0012345678 به سمت مدیرعامل\n" + table_text
        shift = len(text) - len(table_text)
        shifted = tuple(
            tuple(tuple((s + shift, e + shift) for s, e in row) for row in table)
            for table in tables
        )
        records, _ = run(text, shifted)
        assert_verbatim(text, records)
        assert person_named(records, "علی رضایی")["national_id"]["text"] == "0012345678"
        assert person_named(records, "مهدی کرباسیان")


# ---------- edge cases ----------
ORG_KEYS = {
    "doc", "type", "name", "registration_number", "national_id",
    "industry_code", "stock_symbol", "shareholders",
}


def assert_valid_records(records):
    for record in records:
        assert record["doc"] == DOC
        assert record["type"] in {"person", "organization"}
        expected = PERSON_KEYS if record["type"] == "person" else ORG_KEYS
        assert set(record) - {"source_column"} == expected
        for key, value in record.items():
            if key in {"doc", "type", "source_column"}:
                continue
            if key == "shareholders":
                assert isinstance(value, list)
                for item in value:
                    assert item is not None
                    assert_valid_value(item)
            else:
                assert_valid_value(value)
        assert record["name"] is not None
    assert json.loads(json.dumps(records, ensure_ascii=False)) == records


def assert_verbatim(text, records):
    for record in records:
        for value in record.values():
            for item in value if isinstance(value, list) else [value]:
                if isinstance(item, dict):
                    start = item["position"]
                    assert text[start:start + len(item["text"])] == item["text"]