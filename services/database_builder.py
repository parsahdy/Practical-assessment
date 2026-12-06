"""Builds the clean SQLite database from the raw JSON extractions.

The raw layer is never modified. The whole database is rebuilt from it in one
transaction, in a deterministic order, so running twice gives the same database.
"""
import json
import re
import sqlite3
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from services.raw_storage import DEFAULT_OUTPUT_DIR as DEFAULT_RAW_DIR

DEFAULT_DB_PATH = DEFAULT_RAW_DIR.parent / "entities.db"

# Relation kinds the extractor can produce.
#   shareholder: source holds shares of target
#   inspector / auditor: source inspects / audits target
RELATION_KINDS = ("shareholder", "inspector", "auditor")

# ---------- schema ----------

_DROP_ORDER = (  # children first
    "organization_organization_relationships",
    "person_organization_relationships",
    "organization_names",
    "persons",
    "organizations",
    "documents",
)

_SCHEMA = (
    """CREATE TABLE documents (
        document_id INTEGER PRIMARY KEY,
        file_name   TEXT NOT NULL UNIQUE,
        file_type   TEXT NOT NULL
    )""",
    """CREATE TABLE persons (
        person_id   INTEGER PRIMARY KEY,
        full_name   TEXT NOT NULL,
        national_id TEXT UNIQUE
    )""",
    """CREATE TABLE organizations (
        organization_id     INTEGER PRIMARY KEY,
        name                TEXT NOT NULL,
        registration_number TEXT,
        industry_code       TEXT,
        national_identifier TEXT UNIQUE,
        stock_symbol        TEXT
    )""",
    """CREATE TABLE organization_names (
        organization_id INTEGER NOT NULL REFERENCES organizations(organization_id),
        name            TEXT NOT NULL,
        PRIMARY KEY (organization_id, name)
    )""",
    """CREATE TABLE person_organization_relationships (
        relationship_id             INTEGER PRIMARY KEY,
        person_id                   INTEGER NOT NULL REFERENCES persons(person_id),
        organization_id             INTEGER NOT NULL REFERENCES organizations(organization_id),
        role                        TEXT NOT NULL,
        appointed_date              TEXT,
        represented_organization_id INTEGER REFERENCES organizations(organization_id),
        source_document_id          INTEGER NOT NULL REFERENCES documents(document_id),
        source_position             INTEGER
    )""",
    """CREATE UNIQUE INDEX uq_person_organization_relationship
       ON person_organization_relationships
       (person_id, organization_id, role, IFNULL(represented_organization_id, 0),
        source_document_id)""",
    "CREATE INDEX idx_por_person ON person_organization_relationships(person_id)",
    "CREATE INDEX idx_por_organization ON person_organization_relationships(organization_id)",
    # source = the organization that holds the shares or performs the duty,
    # target = the organization the shares belong to or the duty is done for.
    """CREATE TABLE organization_organization_relationships (
        relationship_id        INTEGER PRIMARY KEY,
        source_organization_id INTEGER NOT NULL REFERENCES organizations(organization_id),
        target_organization_id INTEGER NOT NULL REFERENCES organizations(organization_id),
        relationship_type      TEXT NOT NULL
            CHECK (relationship_type IN ('shareholder', 'inspector', 'auditor')),
        role                   TEXT,
        source_document_id     INTEGER NOT NULL REFERENCES documents(document_id),
        source_position        INTEGER,
        CHECK (source_organization_id <> target_organization_id)
    )""",
    """CREATE UNIQUE INDEX uq_organization_relationship
       ON organization_organization_relationships
       (source_organization_id, target_organization_id, relationship_type,
        IFNULL(role, ''), source_document_id)""",
    """CREATE INDEX idx_oor_source
       ON organization_organization_relationships(source_organization_id)""",
    """CREATE INDEX idx_oor_target
       ON organization_organization_relationships(target_organization_id)""",
)

# ---------- cleaning ----------

_LETTER_MAP = str.maketrans({
    "ي": "ی", "ى": "ی", "ك": "ک", "ۀ": "ه", "ة": "ه", "ھ": "ه", "ہ": "ه",
    "ە": "ه", "أ": "ا", "إ": "ا", "ٱ": "ا", "ؤ": "و",
})
_DIGIT_MAP = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_MARKS = re.compile(r"[\u0640\u064B-\u065F\u0670\u200E\u200F\u202A-\u202E\u2066-\u2069]")
_ROLE_FIXES = (  # spelling variants of the same role
    (re.compile(r"(?<!\w)رییس(?!\w)"), "رئیس"),
    (re.compile(r"(?<!\w)نائب(?!\w)"), "نایب"),
    (re.compile(r"(?<!\w)هیات(?!\w)"), "هیئت"),
    (re.compile(r"(?<!\w)نظار(?!\w)"), "ناظر"),
    (re.compile(r"(?<!\w)مدیر\s+عامل(?!\w)"), "مدیرعامل"),
)
_DATE_YMD = re.compile(r"(\d{4})\s*/\s*(\d{1,2})\s*/\s*(\d{1,2})")
_DATE_DMY = re.compile(r"(\d{1,2})\s*/\s*(\d{1,2})\s*/\s*(\d{4})")
_ORG_FORM = re.compile(r"\(?\s*(?:سهامی\s+(?:خاص|عام)|با\s+مسئولیت\s+محدود)\s*\)?")


def _clean_text(value: str) -> str:
    """Unify letter forms and digits, drop marks, collapse whitespace."""
    value = unicodedata.normalize("NFKC", value)
    value = _MARKS.sub("", value).translate(_LETTER_MAP).translate(_DIGIT_MAP)
    return " ".join(value.split())


def _name_key(value: str) -> str:
    """Comparison key: equal for all spellings of the same name."""
    text = _clean_text(value).replace("\u200c", " ")
    return " ".join(text.split()).casefold().strip(" .،,:;-–()")


def _person_key(value: str) -> str:
    """People: spaces are ignored ("شیرمحمد پور" == "شیرمحمدپور")."""
    return _name_key(value).replace(" ", "")


def _org_key(value: str) -> str:
    """Organizations: the legal form and a leading "شرکت" do not identify a company."""
    text = " ".join(_ORG_FORM.sub(" ", _name_key(value)).split())
    if text.startswith("شرکت "):
        text = text[len("شرکت "):]
    return text.strip(" .،,:;-–()")


def _collapse(value: str) -> str:
    return " ".join(value.split())


def _digits(value: str | None) -> str:
    return re.sub(r"\D", "", _clean_text(value)) if value else ""


def _person_id(value: str | None) -> str | None:
    digits = _digits(value)
    if len(digits) in (8, 9):  # Excel and OCR often lose the leading zeros
        digits = digits.zfill(10)
    return digits if len(digits) == 10 else None


def _organization_id(value: str | None) -> str | None:
    digits = _digits(value)
    return digits if len(digits) == 11 else None


def _clean_role(value: str | None) -> str | None:
    if not value:
        return None
    text = _clean_text(value)
    for pattern, replacement in _ROLE_FIXES:
        text = pattern.sub(replacement, text)
    return text or None


def _clean_date(value: str | None) -> str | None:
    """Return YYYY/MM/DD (Solar Hijri, as written in the documents) or None."""
    if not value:
        return None
    text = _clean_text(value)
    match = _DATE_YMD.fullmatch(text)
    if match:
        year, month, day = (int(part) for part in match.groups())
    else:
        match = _DATE_DMY.fullmatch(text)
        if not match:
            return None
        day, month, year = (int(part) for part in match.groups())
    if not (1 <= month <= 12 and 1 <= day <= 31):
        return None
    return f"{year:04d}/{month:02d}/{day:02d}"


# ---------- in-memory model ----------

@dataclass
class Person:
    id: int
    full_name: str
    national_id: str | None


@dataclass
class Organization:
    id: int
    name: str
    registration_number: str | None = None
    industry_code: str | None = None
    national_identifier: str | None = None
    stock_symbol: str | None = None
    aliases: dict[str, None] = field(default_factory=dict)  # ordered set


class _People:
    def __init__(self) -> None:
        self.items: list[Person] = []
        self.by_id: dict[str, Person] = {}
        self.by_name: dict[str, Person] = {}

    def get(self, raw_name: str, national_id: str | None) -> Person:
        """Find the person (by national code, else by name) or create one."""
        key = _person_key(raw_name)
        person = self.by_id.get(national_id) if national_id else None
        if person is None:
            candidate = self.by_name.get(key)
            # the same name with another national code is another person
            if candidate is not None and (
                not national_id or candidate.national_id in (None, national_id)
            ):
                person = candidate
                if national_id and candidate.national_id is None:
                    candidate.national_id = national_id
                    self.by_id[national_id] = candidate
        if person is None:
            person = Person(len(self.items) + 1, _clean_text(raw_name), national_id)
            self.items.append(person)
            if national_id:
                self.by_id[national_id] = person
        self.by_name.setdefault(key, person)
        return person


class _Organizations:
    def __init__(self) -> None:
        self.items: list[Organization] = []
        self.by_id: dict[str, Organization] = {}
        self.by_name: dict[str, Organization] = {}
        self.conflicts: list[dict] = []

    def get(self, raw_name: str, national_id: str | None = None,
            **fields: str | None) -> Organization:
        """Find the organization (by national ID, else by name) or create one."""
        key = _org_key(raw_name)
        org = self.by_id.get(national_id) if national_id else None
        if org is None:
            candidate = self.by_name.get(key)
            # the same name with another national ID is another organization
            if candidate is not None and (
                not national_id or candidate.national_identifier in (None, national_id)
            ):
                org = candidate
                if national_id and candidate.national_identifier is None:
                    candidate.national_identifier = national_id
                    self.by_id[national_id] = candidate
        if org is None:
            org = Organization(
                len(self.items) + 1, _clean_text(raw_name), national_identifier=national_id
            )
            self.items.append(org)
            if national_id:
                self.by_id[national_id] = org
        org.aliases.setdefault(_collapse(raw_name), None)  # every spelling is kept
        self.by_name.setdefault(key, org)
        for attribute, value in fields.items():
            self._merge(org, attribute, value)
        return org

    def _merge(self, org: Organization, attribute: str, value: str | None) -> None:
        if value is None:
            return
        current = getattr(org, attribute)
        if current is None:
            setattr(org, attribute, value)
        elif current != value:
            self.conflicts.append({
                "organization": org.name, "field": attribute,
                "kept": current, "ignored": value,
            })


@dataclass
class _Model:
    documents: dict[str, int]
    people: _People
    organizations: _Organizations
    person_rows: dict[tuple, dict]
    organization_rows: dict[tuple, int | None]
    skipped: list[dict]


def _value_text(value) -> str | None:
    text = value.get("text") if isinstance(value, dict) else None
    return text if isinstance(text, str) and text.strip() else None


def _value_position(value) -> int | None:
    position = value.get("position") if isinstance(value, dict) else None
    return position if type(position) is int else None


def _text(record: dict, key: str) -> str | None:
    return _value_text(record.get(key))


def _position(record: dict, key: str) -> int | None:
    return _value_position(record.get(key))


def _relations_of(record: dict) -> list[tuple[str, dict | None, dict, dict | None]]:
    """(kind, role value, other organization value, other's national ID value)."""
    found = []
    for item in record.get("relations") or []:
        if not isinstance(item, dict) or item.get("kind") not in RELATION_KINDS:
            continue
        found.append((item["kind"], item.get("role"), item.get("organization"),
                      item.get("national_id")))
    for holder in record.get("shareholders") or []:  # raw files from older runs
        found.append(("shareholder", None, holder, None))
    return found


def _build_model(raw: dict[str, list[dict]]) -> _Model:
    people, organizations = _People(), _Organizations()
    documents: dict[str, int] = {}

    def document_id(name: str) -> int:
        return documents.setdefault(name, len(documents) + 1)

    flat: list[tuple[str, dict]] = []
    for file_name, records in raw.items():
        document_id(file_name)
        for record in records:
            doc = record.get("doc") if isinstance(record.get("doc"), str) else file_name
            document_id(doc)
            flat.append((doc, record))

    org_records = [
        (doc, r) for doc, r in flat if r.get("type") == "organization" and _text(r, "name")
    ]
    person_records = [
        (doc, r) for doc, r in flat if r.get("type") == "person" and _text(r, "name")
    ]

    # 1) organizations: those with a national ID first, then the rest by name
    for with_id in (True, False):
        for _, record in org_records:
            national_id = _organization_id(_text(record, "national_id"))
            if bool(national_id) != with_id:
                continue
            registration = _digits(_text(record, "registration_number")) or None
            industry = _digits(_text(record, "industry_code")) or None
            symbol = _text(record, "stock_symbol")
            organizations.get(
                _text(record, "name"), national_id,
                registration_number=registration,
                industry_code=industry,
                stock_symbol=_clean_text(symbol) if symbol else None,
            )

    # 2) people: the same two-step order
    for with_id in (True, False):
        for _, record in person_records:
            national_id = _person_id(_text(record, "national_id"))
            if bool(national_id) == with_id:
                people.get(_text(record, "name"), national_id)

    # 3) person -> organization relationships
    person_rows: dict[tuple, dict] = {}
    skipped: list[dict] = []
    for doc, record in person_records:
        name = _text(record, "name")
        role = _clean_role(_text(record, "role"))
        organization_name = _text(record, "organization")
        reason = (
            "no_role" if not role else "no_organization" if not organization_name else None
        )
        if reason:
            skipped.append({"doc": doc, "name": name, "reason": reason})
            continue

        person = people.get(name, _person_id(_text(record, "national_id")))
        organization = organizations.get(organization_name)
        represented_name = _text(record, "represented_organization")
        represented = organizations.get(represented_name) if represented_name else None
        date = _clean_date(_text(record, "appointment_date"))

        key = (
            person.id, organization.id, role,
            represented.id if represented else None, document_id(doc),
        )
        row = person_rows.get(key)
        if row is None:
            person_rows[key] = {
                "appointed_date": date, "source_position": _position(record, "name"),
            }
        elif row["appointed_date"] is None:
            row["appointed_date"] = date  # keep the first date that is known

    # 4) organization -> organization relationships (shareholder, inspector, auditor)
    organization_rows: dict[tuple, int | None] = {}
    for doc, record in org_records:
        target = organizations.get(
            _text(record, "name"), _organization_id(_text(record, "national_id"))
        )
        for kind, role_value, other, other_id in _relations_of(record):
            other_name = _value_text(other)
            if other_name is None:
                continue
            source = organizations.get(other_name, _organization_id(_value_text(other_id)))
            if source is target:
                continue
            role = _clean_role(_value_text(role_value)) or ""
            key = (source.id, target.id, kind, role, document_id(doc))
            organization_rows.setdefault(key, _value_position(other))

    return _Model(documents, people, organizations, person_rows, organization_rows, skipped)


# ---------- reading the raw layer ----------

def _natural_key(path: Path) -> list:
    return [int(p) if p.isdecimal() else p for p in re.split(r"(\d+)", path.name.lower())]


def _load_raw(raw_dir: Path) -> dict[str, list[dict]]:
    if not raw_dir.is_dir():
        raise FileNotFoundError(f"raw extraction folder not found: {raw_dir}")
    raw: dict[str, list[dict]] = {}
    for path in sorted(raw_dir.glob("*.json"), key=_natural_key):
        try:
            records = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"invalid JSON in {path.name}: {exc}") from exc
        if not isinstance(records, list):
            raise ValueError(f"{path.name} must contain a JSON list")
        raw[path.name[: -len(".json")]] = [r for r in records if isinstance(r, dict)]
    return raw


# ---------- writing the database ----------

def _write(db_path: Path, model: _Model) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(db_path, isolation_level=None)  # explicit transaction
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("BEGIN")
        try:
            for table in _DROP_ORDER:
                connection.execute(f"DROP TABLE IF EXISTS {table}")
            for statement in _SCHEMA:
                connection.execute(statement)

            connection.executemany(
                "INSERT INTO documents VALUES (?, ?, ?)",
                [
                    (number, name, Path(name).suffix.lstrip(".").lower() or "unknown")
                    for name, number in model.documents.items()
                ],
            )
            connection.executemany(
                "INSERT INTO persons VALUES (?, ?, ?)",
                [(p.id, p.full_name, p.national_id) for p in model.people.items],
            )
            connection.executemany(
                "INSERT INTO organizations VALUES (?, ?, ?, ?, ?, ?)",
                [
                    (o.id, o.name, o.registration_number, o.industry_code,
                     o.national_identifier, o.stock_symbol)
                    for o in model.organizations.items
                ],
            )
            connection.executemany(
                "INSERT INTO organization_names VALUES (?, ?)",
                [(o.id, alias) for o in model.organizations.items for alias in o.aliases],
            )
            connection.executemany(
                "INSERT INTO person_organization_relationships VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (number, person, organization, role, row["appointed_date"],
                     represented, document, row["source_position"])
                    for number, ((person, organization, role, represented, document), row)
                    in enumerate(model.person_rows.items(), start=1)
                ],
            )
            connection.executemany(
                "INSERT INTO organization_organization_relationships VALUES (?, ?, ?, ?, ?, ?, ?)",
                [
                    (number, source, target, kind, role or None, document, position)
                    for number, ((source, target, kind, role, document), position)
                    in enumerate(model.organization_rows.items(), start=1)
                ],
            )

            problems = connection.execute("PRAGMA foreign_key_check").fetchall()
            if problems:
                raise sqlite3.IntegrityError(f"foreign key problems: {problems[:5]}")
            connection.execute("COMMIT")
        except BaseException:
            connection.execute("ROLLBACK")
            raise
    finally:
        connection.close()


# ---------- public entry point ----------

def build_database(raw_dir: str | Path = DEFAULT_RAW_DIR,
                   db_path: str | Path = DEFAULT_DB_PATH) -> dict:
    """Rebuild the SQLite database from the raw JSON files; return a summary."""
    model = _build_model(_load_raw(Path(raw_dir)))
    _write(Path(db_path), model)
    return {
        "documents": len(model.documents),
        "persons": len(model.people.items),
        "organizations": len(model.organizations.items),
        "person_organization_relationships": len(model.person_rows),
        "organization_organization_relationships": len(model.organization_rows),
        "skipped_person_records": model.skipped,
        "conflicts": model.organizations.conflicts,
    }