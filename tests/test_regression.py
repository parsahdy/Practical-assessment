"""Regression test on the real corpus.

Every expectation comes from the manual review of the extraction output
(tests/expected.json). A failing case is a known gap, not necessarily a bug in
the test. Set CORPUS_DIR to use another folder.
"""
import json
import os
import re
from pathlib import Path

import pytest

from services.entity_extractor import View, extract
from services.document_parser import parse_folder

CORPUS = Path(os.environ.get("CORPUS_DIR", r"D:\python\Practical assessment\corpus"))
EXPECTED = json.loads((Path(__file__).parent / "expected.json").read_text(encoding="utf-8"))
 
pytestmark = pytest.mark.skipif(not CORPUS.is_dir(), reason="corpus folder not found")

FORBIDDEN_WORDS = {
    "شد", "شدند", "گردید", "گردیدند", "خواهد", "بود", "نمی", "باشد", "بلامانع",
    "تصمیمات", "انتخاب", "تعیین",
}

# ---------- comparison helpers ----------

_ROLE_FIXES = (
    (re.compile(r"(?<!\w)رییس(?!\w)"), "رئیس"),
    (re.compile(r"(?<!\w)هیات(?!\w)"), "هیئت"),
    (re.compile(r"(?<!\w)نائب(?!\w)"), "نایب"),
    (re.compile(r"(?<!\w)نظار(?!\w)"), "ناظر"),
    (re.compile(r"(?<!\w)مدیر عامل(?!\w)"), "مدیرعامل"),
)
_FORM = re.compile(r"\(?\s*(?:سهامی (?:خاص|عام)|با مسئولیت محدود)\s*\)?")


def norm(value: str) -> str:
    """Same letters, digits and spacing on both sides of a comparison."""
    text = " ".join(View(value).text.split())
    for pattern, replacement in _ROLE_FIXES:
        text = pattern.sub(replacement, text)
    return text.strip(" .،,:;-–()")


def core(value: str) -> str:
    """An organization name without legal form and without a leading "شرکت"."""
    text = " ".join(_FORM.sub(" ", norm(value)).split())
    return text[len("شرکت "):] if text.startswith("شرکت ") else text


def squash(value: str) -> str:
    return norm(value).replace(" ", "")


def digits(value: str | None) -> str:
    return re.sub(r"\D", "", norm(value)) if value else ""


def val(record: dict, key: str) -> str | None:
    value = record.get(key)
    return value.get("text") if isinstance(value, dict) else None


def values_of(record: dict):
    """Every {"text", "position"} value of a record, also inside lists and relations."""
    def walk(value):
        if isinstance(value, dict):
            if set(value) == {"text", "position"}:
                yield value
            else:
                for item in value.values():
                    yield from walk(item)
        elif isinstance(value, list):
            for item in value:
                yield from walk(item)

    for key, value in record.items():
        if key not in {"doc", "type", "source_column", "kind"}:
            yield from walk(value)


def relations_of(records: list[dict]) -> list[dict]:
    found = []
    for record in records:
        if record["type"] != "organization":
            continue
        for relation in record.get("relations") or []:
            found.append({
                "kind": relation.get("kind"),
                "role": val(relation, "role"),
                "source": val(relation, "organization"),
                "source_id": digits(val(relation, "national_id")),
                "target": val(record, "name"),
            })
    return found


# ---------- matching one expectation ----------

def _org_matches(record: dict, spec: dict) -> bool:
    name = val(record, "name")
    if "name" in spec and core(name or "") != core(spec["name"]):
        return False
    if "national_id" in spec and digits(val(record, "national_id")) != spec["national_id"]:
        return False
    if "stock_symbol" in spec and norm(val(record, "stock_symbol") or "") != norm(spec["stock_symbol"]):
        return False
    if "industry_code" in spec and digits(val(record, "industry_code")) != spec["industry_code"]:
        return False
    return True


def _person_matches(record: dict, spec: dict) -> bool:
    if squash(val(record, "name") or "") != squash(spec["name"]):
        return False
    if "national_id" in spec and digits(val(record, "national_id")) != spec["national_id"]:
        return False
    if "role" in spec and norm(spec["role"]) not in norm(val(record, "role") or ""):
        return False
    if "represented" in spec and core(val(record, "represented_organization") or "") != core(spec["represented"]):
        return False
    if "organization_contains" in spec and norm(spec["organization_contains"]) not in norm(
        val(record, "organization") or ""
    ):
        return False
    return True


def _relation_matches(relation: dict, spec: dict) -> bool:
    if relation["kind"] != spec["kind"]:
        return False
    if "source_id" in spec and relation["source_id"] != spec["source_id"]:
        return False
    if "source" in spec and core(relation["source"] or "") != core(spec["source"]):
        return False
    if "target" in spec and core(relation["target"] or "") != core(spec["target"]):
        return False
    if "role" in spec and norm(spec["role"]) not in norm(relation["role"] or ""):
        return False
    return True


# ---------- fixtures and cases ----------

@pytest.fixture(scope="module")
def results():
    """stem -> (text, records) for every document that parses."""
    found = {}
    for document in parse_folder(CORPUS):
        if document.ok:
            records, _ = extract(document.name, document.text, document.tables)
            found[Path(document.name).stem] = (document.text, records)
    return found


def _cases(section: str):
    for stem, expectation in EXPECTED.items():
        for index, spec in enumerate(expectation.get(section, [])):
            yield pytest.param(stem, spec, id=f"{stem}-{section}-{index}")


def _records(results, stem: str) -> list[dict]:
    if stem not in results:
        pytest.skip(f"{stem} was not parsed (missing file or parse error)")
    return results[stem][1]


# ---------- expectations: what must exist ----------

@pytest.mark.parametrize(("stem", "spec"), _cases("organizations"))
def test_organization_exists(results, stem, spec):
    records = _records(results, stem)
    orgs = [r for r in records if r["type"] == "organization"]
    assert any(_org_matches(r, spec) for r in orgs), (
        f"missing organization {spec}; found: {[val(r, 'name') for r in orgs]}"
    )


@pytest.mark.parametrize(("stem", "spec"), _cases("persons"))
def test_person_exists(results, stem, spec):
    records = _records(results, stem)
    people = [r for r in records if r["type"] == "person"]
    assert any(_person_matches(r, spec) for r in people), (
        f"missing person {spec}; found: "
        f"{[(val(r, 'name'), val(r, 'national_id'), val(r, 'role'), val(r, 'represented_organization')) for r in people]}"
    )


@pytest.mark.parametrize(("stem", "spec"), _cases("relations"))
def test_relation_exists(results, stem, spec):
    relations = relations_of(_records(results, stem))
    assert any(_relation_matches(r, spec) for r in relations), (
        f"missing relation {spec}; found: {relations}"
    )


# ---------- expectations: what must not exist ----------

@pytest.mark.parametrize(
    ("stem", "name"),
    [
        pytest.param(stem, name, id=f"{stem}-absent-{index}")
        for stem, expectation in EXPECTED.items()
        for index, name in enumerate(expectation.get("absent_organizations", []))
    ],
)
def test_wrong_organization_is_absent(results, stem, name):
    records = _records(results, stem)
    names = [val(r, "name") or "" for r in records if r["type"] == "organization"]
    assert all(norm(n) != norm(name) for n in names), f"wrong organization present: {name}"


# ---------- rules for every document ----------

def _all(results):
    for stem, (text, records) in sorted(results.items()):
        yield stem, text, records


def test_values_are_verbatim_slices_of_the_text(results):
    problems = []
    for stem, text, records in _all(results):
        for record in records:
            for value in values_of(record):
                start = value["position"]
                if text[start:start + len(value["text"])] != value["text"]:
                    problems.append((stem, value))
    assert not problems, problems[:5]


def test_names_never_cross_a_cell_or_a_line(results):
    problems = [
        (stem, val(r, "name")) for stem, _, records in _all(results) for r in records
        if re.search(r"[\t\n]", val(r, "name") or "")
    ]
    assert not problems, problems[:5]


def test_regulator_and_sentence_fragments_are_not_organizations(results):
    problems = []
    for stem, _, records in _all(results):
        for record in records:
            if record["type"] != "organization":
                continue
            name = norm(val(record, "name") or "")
            if name.startswith("سازمان بورس") or FORBIDDEN_WORDS & set(name.split()):
                problems.append((stem, name))
    assert not problems, problems[:10]


def test_national_ids_have_the_right_length(results):
    problems = []
    for stem, _, records in _all(results):
        for record in records:
            ident = digits(val(record, "national_id"))
            if ident and len(ident) != (10 if record["type"] == "person" else 11):
                problems.append((stem, val(record, "name"), ident))
    assert not problems, problems[:10]


def test_a_person_is_not_listed_both_with_and_without_a_national_id(results):
    problems = []
    for stem, _, records in _all(results):
        people = [r for r in records if r["type"] == "person"]
        with_id = {squash(val(r, "name")) for r in people if val(r, "national_id")}
        problems += [
            (stem, val(r, "name")) for r in people
            if not val(r, "national_id") and squash(val(r, "name")) in with_id
        ]
    assert not problems, problems[:10]