"""Tests for extractor.py: people, organizations, shareholders, JSON format and types."""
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
    "industry_code", "stock_symbol", "shareholders",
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
HOLDS_SHARES = "شرکت الف دارای 20 درصد از سهام شرکت ب است"
SHAREHOLDER_LIST = "سهامداران شرکت الف عبارتند از: شرکت ب، شرکت ج و شرکت د."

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

SHAREHOLDER_HEADER = ["نام سهامدار", "شناسه ملی", "تعداد سهام", "درصد سهام"]
SHAREHOLDER_ROWS = [
    ["شرکت سرمایه گذاری الف", "10101972093", "1000", "40"],
    ["علی رضایی", "0012345678", "500", "20"],   # a person: skipped
    ["سرمایه گذاری سامان", "", "300", "10"],     # no ID, but the name is a company
    ["مهدی کرباسیان", "", "200", "5"],           # cannot be classified: reported
]
PAIR_HEADER = ["نام شرکت", "نام سهامدار", "شناسه ملی"]
PAIR_ROWS = [
    ["شرکت الف", "شرکت ب", "10101972093"],
    ["شرکت الف", "شرکت ج", "10102703061"],
    ["شرکت د", "شرکت ب", "10101972093"],
]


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


def shifted_table(prefix, *grids):
    """Text = prefix + table; the table spans are moved after the prefix."""
    table_text, tables = make_tables(*grids)
    shift = len(prefix)
    moved = tuple(
        tuple(tuple((s + shift, e + shift) for s, e in row) for row in table)
        for table in tables
    )
    return prefix + table_text, moved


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


def texts(values):
    return [value["text"] for value in values]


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
            for item in value if isinstance(value, list) else [value]:
                if isinstance(item, dict):
                    start = item["position"]
                    assert text[start:start + len(item["text"])] == item["text"]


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
                assert record["type"] == "organization"
                assert isinstance(value, list)
                for item in value:
                    assert item is not None
                    assert_valid_value(item)
            else:
                assert_valid_value(value)
        assert record["name"] is not None  # a record without a name is useless
    assert json.loads(json.dumps(records, ensure_ascii=False)) == records


CASES = {
    "prose_person": (PROSE_PERSON, ()),
    "prose_org": (PROSE_ORG, ()),
    "headline_org": (HEADLINE_ORG, ()),
    "org_all_fields": (ORG_WITH_ALL_FIELDS, ()),
    "org_and_person": (ORG_AND_PERSON, ()),
    "person_with_date": (PERSON_WITH_DATE, ()),
    "person_with_represented": (PERSON_WITH_REPRESENTED, ()),
    "two_people": (TWO_PEOPLE, ()),
    "holds_shares": (HOLDS_SHARES, ()),
    "shareholder_list": (SHAREHOLDER_LIST, ()),
    "people_table": make_tables([HEADER, ROW_LEGAL, ROW_NATURAL]),
    "org_table": make_tables([ORG_HEADER, ORG_ROW]),
    "continued_table": make_tables([HEADER, ROW_LEGAL], [ROW_NATURAL]),
    "shareholder_table": shifted_table(
        "فهرست سهامداران شرکت نیرو گستران پارمیدا به شماره ثبت 33371 به شرح جدول زیر است\n",
        [SHAREHOLDER_HEADER, *SHAREHOLDER_ROWS],
    ),
    "pair_table": make_tables([PAIR_HEADER, *PAIR_ROWS]),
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