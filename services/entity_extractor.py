"""Rule-based extraction of people and organizations.

Matching runs on a normalized view of the text; every extracted value is
sliced from the ORIGINAL text, so text[position:position+len] == value.
"""
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass

Span = tuple[int, int]
Row = Sequence[Span]
Table = Sequence[Row]

# ---------- normalized view ----------

_CHAR_MAP = str.maketrans(
    "يىكھہەۀةأإٱؤ۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩",
    "ییکهههههاااو01234567890123456789",
)
_PRESENTATION = re.compile(r"[\uFB50-\uFDFF\uFE70-\uFEFC]")
_IGNORED = re.compile(r"[\u0640\u064B-\u065F\u0670\u200E\u200F\u202A-\u202E\u2066-\u2069]")
_TRIM = " \n\t:،,؛.-–"


class View:
    """Normalized copy of text[start:end] that maps back to original offsets."""

    def __init__(self, source: str, start: int = 0, end: int | None = None) -> None:
        chars: list[str] = []
        index: list[int] = []
        for i in range(start, len(source) if end is None else end):
            piece = source[i]
            if _PRESENTATION.match(piece):
                piece = unicodedata.normalize("NFKC", piece)
            for char in piece.translate(_CHAR_MAP):
                if _IGNORED.match(char):
                    continue
                if char.isspace() or char == "\u200c":
                    char = "\n" if char in "\r\n" else " "
                    if chars and chars[-1] in " \n":  # collapse whitespace
                        if char == "\n":
                            chars[-1] = "\n"
                        continue
                chars.append(char)
                index.append(i)
        self.source = source
        self.text = "".join(chars)
        self._index = index

    def value(self, start: int, end: int) -> dict | None:
        while start < end and self.text[start] in _TRIM:
            start += 1
        while end > start and self.text[end - 1] in _TRIM:
            end -= 1
        if start >= end:
            return None
        first, last = self._index[start], self._index[end - 1] + 1
        return {"text": self.source[first:last], "position": first}


def _first(view: View, pattern: re.Pattern, start: int, end: int) -> dict | None:
    match = pattern.search(view.text, start, end)
    return view.value(*match.span("v")) if match else None


def _key(value: dict) -> str:
    """Comparison key of a value: normalized, single-spaced."""
    return " ".join(View(value["text"]).text.split())


# ---------- patterns (written for normalized text) ----------

_WORD = r"[^\W\d_]+(?!\w)"

_PERSON = re.compile(r"(?<!\w)(?:آقای|اقای|خانم)(?!\w)")
_NAME_END = (
    r"$|[^\w\s]|\d|(?:(?:به|با|دارای|دارنده|فرزند|به سمت|بعنوان|را|که|از|جهت|برای|تا"
    r"|و\s+(?:آقای|اقای|خانم)|کد\s*ملی|شماره\s*ملی)(?!\w))"
)
_NAME = re.compile(rf"\s*:?\s*(?P<v>{_WORD}(?:\s+{_WORD}){{0,5}}?)\s*(?={_NAME_END})")

_ROLE_START = r"(?:رئیس|رییس|نایب|نائب|مدیر\s*عامل|مدیر|عضو|قائم|حسابرس|بازرس|منشی|سرپرست|معاون)"
_ROLE_NEXT = (
    r"(?:رئیس|رییس|نایب|نائب|مدیر\s*عامل|مدیره|مدیر|عامل|عضو|اصلی|علی\s*البدل"
    r"|هیئت|هیات|قائم|مقام|حسابرس|بازرس|منشی|سرپرست|معاون)"
)
_ROLE = rf"(?P<v>{_ROLE_START}(?!\w)(?:\s+(?:و\s+)?{_ROLE_NEXT}(?!\w))*)"
_ROLE_AFTER_MARKER = re.compile(rf"(?:به\s*سمت|به سمت|به\s*عنوان|بعنوان)\s+{_ROLE}")
_ANY_ROLE = re.compile(rf"(?<!\w){_ROLE}")

_PERSON_ID = re.compile(r"(?:کد|شماره)\s*ملی\s*:?\s*(?P<v>(?<!\d)\d{10}(?!\d))")

_ORG_END = (
    r"$|\n|[^\w\s]|\d|(?:(?:شرکت\s+(?:سهامی|با)"
    r"|و\s+(?:شرکت|موسسه|شناسه|شماره|آقای|اقای|خانم)"
    r"|سهامی|سهامدار|سهامداران|سهام|دارای|دارنده|مالک|صاحب|عبارتند|عبارت|شامل"
    r"|به|با|در|از|که|را|می|است|مورخ|شماره|شناسه|نماد|ثبت|آقای|اقای|خانم"
    r"|گردید|اعلام|برای|جهت|تا)(?!\w))"
)
_NOT_NAME = r"سهامی|مذکور|فوق|مزبور|های|ها|خود|مادر|با|در|به|از|و"
_ORG = re.compile(
    rf"(?<!\w)(?P<v>(?:شرکت|موسسه|صندوق|بانک|سازمان|هلدینگ)(?!\w)"
    rf"(?! *(?:{_NOT_NAME})(?!\w))(?: +{_WORD}){{1,8}}?)\s*(?={_ORG_END})"
)
_REPRESENTED = re.compile(
    rf"(?:نمایندگی|نماینده|نیابت)(?:\s+از)?(?:\s+طرف)?\s+"
    rf"(?P<v>{_WORD}(?:\s+{_WORD}){{0,7}}?)\s*(?={_ORG_END})"
)
_REPRESENTS_BEFORE = re.compile(r"(?:نمایندگی|نماینده|نیابت)(?:\s+از)?\s*$")

_ORG_DETAILS = {
    "registration_number": re.compile(
        r"(?:شماره\s*ثبت|ثبت\s*شده\s*به\s*شماره)\s*:?\s*(?P<v>\d+)"
    ),
    "national_id": re.compile(r"شناسه\s*ملی\s*:?\s*(?P<v>(?<!\d)\d{11}(?!\d))"),
    "industry_code": re.compile(r"کد\s*(?:صنعت|آیسیک|ISIC)\s*:?\s*(?P<v>\d+)"),
    "stock_symbol": re.compile(r"نماد\s*:\s*(?P<v>\w+)"),
}

# Shareholder relations in running text.
# Rule 1: "<A> دارای ۲۰ درصد از سهام <B>"  ->  A is a shareholder of B.
_HOLDS = re.compile(
    r"\s*(?:که\s+)?(?:دارای|دارنده|مالک|صاحب)\s+(?:[\d.,/٪%]+\s*)?"
    r"(?:درصد\s+)?(?:از\s+)?(?:کل\s+)?سهام\s*"
)
# Rule 2: "سهامداران <B> عبارتند از: <A1>، <A2> و <A3>"
_LIST_HEAD = re.compile(r"سهامداران(?:\s+عمده)?\s*")
_LIST_INTRO = re.compile(
    r"\s*(?:(?:عبارتند|عبارت\s+است)\s+از"
    r"|به\s+شرح(?:\s+(?:ذیل|زیر))?(?:\s+می\s*باشد)?|شامل)?\s*:?\s*"
)
_LIST_GAP = re.compile(r"(?:[\s()،,؛;:•*\-–%٪]|\d+(?:[.,/]\d+)*|درصد|و(?!\w))*")

_LEGAL_PREFIX = re.compile(
    r"(?:شرکت|موسسه|بانک|سازمان|هلدینگ|صندوق|گروه|بنیاد|سرمایه\s*گذاری|توسعه"
    r"|کارگزاری|بیمه|تعاونی|مجتمع)(?!\w)"
)

_DATE = (
    r"(?P<v>(?<!\d)(?:1[34]\d{2}\s*/\s*\d{1,2}\s*/\s*\d{1,2}"
    r"|\d{1,2}\s*/\s*\d{1,2}\s*/\s*1[34]\d{2})(?!\d))"
)
_MEETING_DATES = (  # ordered by priority: the board meeting comes first
    re.compile(rf"هی(?:ئ|ا)ت\s*مدیره\s*مورخه?\s*:?\s*{_DATE}"),
    re.compile(rf"(?:صورت\s*جلسه|مصوبه|جلسه|مجمع)[^.]{{0,80}}?مورخه?\s*:?\s*{_DATE}"),
)

_NUMBER = re.compile(r"(?<!\d)(?P<v>\d+)(?!\d)")
_PLACEHOLDER = re.compile(r"(?:فاقد|ندارد|بدون|نامشخص)(?!\w)")
_LETTER = re.compile(r"[^\W\d_]")
_DIGIT = re.compile(r"\d")

# ---------- records ----------

_PERSON_FIELDS = (
    "name", "national_id", "role", "appointment_date", "organization",
    "represented_organization", "multi_company_executive",
    "over_three_companies_non_executive",
)
_ORG_FIELDS = (
    "name", "registration_number", "national_id", "industry_code", "stock_symbol",
)


def _person(doc: str, **values) -> dict:
    fields = {field: values.get(field) for field in _PERSON_FIELDS}
    return {"doc": doc, "type": "person", **fields}


def _organization(doc: str, **values) -> dict:
    fields = {field: values.get(field) for field in _ORG_FIELDS}
    # Companies that hold shares in this organization: a list of values
    shareholders = list(values.get("shareholders") or [])
    return {"doc": doc, "type": "organization", **fields, "shareholders": shareholders}


def _add_shareholder(record: dict, holder: dict) -> None:
    """Add a shareholder name once (compared on the normalized text)."""
    key = _key(holder)
    if all(_key(item) != key for item in record["shareholders"]):
        record["shareholders"].append(holder)


# ---------- running text ----------

@dataclass(eq=False)
class Mention:
    """One organization found in running text."""

    record: dict
    primary: bool      # the company the document is about
    represented: bool  # named only as "represented by ..."
    view: View
    start: int         # normalized offsets of the name
    end: int


def _with_windows(matches: list, length: int, size: int):
    """Each mention owns the text up to the next mention (at most `size`)."""
    for i, match in enumerate(matches):
        following = matches[i + 1].start() if i + 1 < len(matches) else length
        yield match, min(following, match.end() + size)


def _prose_organizations(doc: str, view: View):
    matches = list(_ORG.finditer(view.text))
    for match, end in _with_windows(matches, len(view.text), 250):
        name = view.value(*match.span("v"))
        if name is None:
            continue
        details = {
            field: _first(view, pattern, match.end(), end)
            for field, pattern in _ORG_DETAILS.items()
        }
        represented = bool(_REPRESENTS_BEFORE.search(
            view.text, max(0, match.start() - 30), match.start()
        ))
        primary = not represented and any(details.values())
        record = _organization(doc, name=name, **details)
        yield Mention(record, primary, represented, view, *match.span("v"))


def _prose_shareholders(view: View, mentions: list[Mention]) -> None:
    """Fill the `shareholders` of organizations from sentences and lists."""
    # Rule 1: "<A> holds N% of the shares of <B>"
    for first, second in zip(mentions, mentions[1:]):
        if first.end <= second.start and _HOLDS.fullmatch(
            view.text, first.end, second.start
        ):
            _add_shareholder(second.record, first.record["name"])

    # Rule 2: "shareholders of <B> are: <A1>, <A2> and <A3>"
    by_start = {mention.start: i for i, mention in enumerate(mentions)}
    for head in _LIST_HEAD.finditer(view.text):
        index = by_start.get(head.end())
        if index is None:
            continue
        target = mentions[index]
        position = _LIST_INTRO.match(view.text, target.end).end()
        for member in mentions[index + 1:]:
            if member.start < position or not _LIST_GAP.fullmatch(
                view.text, position, member.start
            ):
                break
            _add_shareholder(target.record, member.record["name"])
            position = member.end


def _main_organization(mentions: list[Mention], position: int) -> dict | None:
    """The company in which a person mentioned at `position` holds the role."""
    primary = [m.record["name"] for m in mentions if m.primary]
    if primary:
        before = [n for n in primary if n["position"] <= position]
        return before[-1] if before else primary[0]
    others = [m.record["name"] for m in mentions if not m.represented]
    return others[0] if others else None


def _subject_record(mentions: list[Mention], position: int) -> dict | None:
    """The organization record a table at `position` most likely talks about."""
    candidates = [m.record for m in mentions if not m.represented]
    before = [r for r in candidates if r["name"]["position"] < position]
    if before:
        return before[-1]
    return candidates[0] if candidates else None


def _prose_people(doc: str, view: View, mentions: list[Mention],
                  date: dict | None, unresolved: list):
    anchors = list(_PERSON.finditer(view.text))
    for anchor, end in _with_windows(anchors, len(view.text), 300):
        match = _NAME.match(view.text, anchor.end())
        name = view.value(*match.span("v")) if match else None
        if name is None:
            snippet = view.value(anchor.start(), min(len(view.text), anchor.start() + 80))
            unresolved.append({"doc": doc, "reason": "name_not_found", "snippet": snippet})
            continue
        after = match.end()
        yield _person(
            doc,
            name=name,
            national_id=_first(view, _PERSON_ID, after, end),
            role=(_first(view, _ROLE_AFTER_MARKER, after, end)
                  or _first(view, _ANY_ROLE, after, end)),
            appointment_date=date,
            organization=_main_organization(mentions, name["position"]),
            represented_organization=_first(view, _REPRESENTED, after, end),
        )


# ---------- tables ----------

def _column_field(header: str) -> str | None:
    """Map a header (normalized, without whitespace) to a field. Order matters."""
    if not header or len(header) > 60:
        return None
    if "بیش از" in header:
        if "3" in header or "سه" in header:
            return "over_three_companies_non_executive"
        return "multi_company_executive"
    if "سهامدار" in header and not any(
        word in header for word in ("ملی", "ثبت", "درصد", "تعداد", "کد")
    ):
        return "shareholder"
    if "سهام" in header and "تعداد" in header:
        return "share_count"
    if "درصد" in header and ("سهام" in header or "مالکیت" in header):
        return "share_percent"
    if "ملی" in header and "ثبت" in header:
        return "member_id"
    if "کدملی" in header or "شمارهملی" in header:
        return "national_id"
    if "شناسه ملی" in header:
        return "org_national_id"
    if "شماره ثبت" in header:
        return "registration_number"
    old = "قدیم" in header or "قبلی" in header
    if "نماینده" in header:
        return "previous_representative" if old else "representative"
    if "عضو" in header and "نام" in header:
        return "old_member" if old else "member"
    if header == "نام" or "نام و نامخانوادگی" in header:
        return "name"
    if header in {"شرکت", "نام شرکت", "سازمان", "نام سازمان"}:
        return "organization"
    if "کدصنعت" in header:
        return "industry_code"
    if header.startswith("نماد"):
        return "stock_symbol"
    if "تاریخ" in header and ("جلسه" in header or "انتصاب" in header):
        return "appointment_date"
    if header.startswith("سمت"):
        return "role"
    return None


def _find_header(text: str, rows: Sequence[Row]) -> tuple[int, dict] | None:
    for number, row in enumerate(rows):
        columns: dict[str, int] = {}
        for index, (start, end) in enumerate(row):
            field = _column_field("".join(View(text, start, end).text.split()))
            if field:
                columns.setdefault(field, index)
        if len(columns) >= 2:
            return number, columns
    return None


def _plan_tables(text: str, tables: Sequence[Table]):
    """Yield (region, columns, data_rows) for every table we understand."""
    previous = None  # (columns, width), for tables continued on the next page
    for table in tables:
        rows = [row for row in table if row]
        if not rows:
            continue
        header = _find_header(text, rows)
        if header:
            number, columns = header
            previous = columns, len(rows[number])
            first, data = number, rows[number + 1:]
        elif previous and len(rows[0]) == previous[1]:
            columns, first, data = previous[0], 0, rows
        else:
            continue  # unknown table: it is processed as running text
        yield (rows[first][0][0], rows[-1][-1][1]), columns, data


def _cell(text: str, row: Row, columns: dict, field: str) -> dict | None:
    index = columns.get(field)
    if index is None or index >= len(row):
        return None
    view = View(text, *row[index])
    return view.value(0, len(view.text))


def _number(text: str, row: Row, columns: dict, field: str) -> dict | None:
    index = columns.get(field)
    if index is None or index >= len(row):
        return None
    view = View(text, *row[index])
    return _first(view, _NUMBER, 0, len(view.text))


def _as_name(value: dict | None, digits_allowed: bool = False) -> dict | None:
    if value is None:
        return None
    normalized = View(value["text"]).text
    if _PLACEHOLDER.match(normalized) or not _LETTER.search(normalized):
        return None
    if not digits_allowed and _DIGIT.search(normalized):
        return None
    return value


def _table_records(doc: str, text: str, columns: dict, rows: Sequence[Row],
                   mentions: list[Mention], date: dict | None):
    for row in rows:
        if _find_header(text, [row]):
            continue  # repeated header

        def get(field):
            return _cell(text, row, columns, field)

        def number(field):
            return _number(text, row, columns, field)

        member = _as_name(get("member"), digits_allowed=True)
        member_id = number("member_id")
        id_length = len(member_id["text"]) if member_id else 0
        member_is_person = id_length == 10

        represented = None
        if member and not member_is_person:
            represented = member
            yield _organization(
                doc,
                name=member,
                national_id=member_id if id_length == 11 else None,
                registration_number=member_id if id_length != 11 else None,
            )
            old_member = _as_name(get("old_member"), digits_allowed=True)
            if old_member:
                yield _organization(doc, name=old_member)

        organization = _as_name(get("organization"), digits_allowed=True)
        if organization:
            yield _organization(
                doc,
                name=organization,
                registration_number=number("registration_number"),
                national_id=number("org_national_id"),
                industry_code=number("industry_code"),
                stock_symbol=get("stock_symbol"),
            )
        employer = organization or _main_organization(mentions, row[0][0])

        # priority order: the first valid one owns the row's id, role and flags
        candidates = [
            ("representative", _as_name(get("representative"))),
            ("member", _as_name(member) if member_is_person else None),
            ("name", _as_name(get("name"))),
            ("previous_representative", _as_name(get("previous_representative"))),
        ]
        people = [(column, name) for column, name in candidates if name]
        for rank, (column, name) in enumerate(people):
            details = {}
            if rank == 0:
                details = {
                    "national_id": number("national_id")
                    or (member_id if member_is_person else None),
                    "role": get("role"),
                    "appointment_date": get("appointment_date") or date,
                    "multi_company_executive": get("multi_company_executive"),
                    "over_three_companies_non_executive": get(
                        "over_three_companies_non_executive"
                    ),
                }
            record = _person(
                doc,
                name=name,
                organization=employer,
                represented_organization=represented,
                **details,
            )
            record["source_column"] = column
            yield record


def _holder_kind(name: dict, ident: dict | None) -> str:
    """legal (a company), person, or unknown."""
    length = len(ident["text"]) if ident else 0
    if length == 11 or _LEGAL_PREFIX.match(View(name["text"]).text):
        return "legal"  # legal entities have an 11-digit national ID
    return "person" if length == 10 else "unknown"


def _shareholder_table(doc: str, text: str, columns: dict, rows: Sequence[Row],
                       mentions: list[Mention], region_start: int,
                       unresolved: list) -> list[dict]:
    """A table listing the shareholders of a company.

    The company is the table's own "company" column when it has one, otherwise
    the organization named closest before the table. Only legal entities are
    kept; people are skipped, and rows that cannot be classified are reported.
    """
    created: list[dict] = []
    targets: dict[str, dict] = {}
    subject: dict | None = None
    looked_up = False

    for row in rows:
        if _find_header(text, [row]):
            continue  # repeated header

        holder = _as_name(_cell(text, row, columns, "shareholder"), digits_allowed=True)
        if holder is None:
            continue
        ident = (
            _number(text, row, columns, "org_national_id")
            or _number(text, row, columns, "national_id")
            or _number(text, row, columns, "member_id")
        )
        kind = _holder_kind(holder, ident)
        if kind == "person":
            continue
        if kind == "unknown":
            unresolved.append(
                {"doc": doc, "reason": "shareholder_type_unknown", "snippet": holder}
            )
            continue

        company = _as_name(_cell(text, row, columns, "organization"), digits_allowed=True)
        if company:
            target = targets.get(_key(company))
            if target is None:
                target = _organization(doc, name=company)
                targets[_key(company)] = target
                created.append(target)
        else:
            if not looked_up:
                subject = _subject_record(mentions, region_start)
                looked_up = True
            if subject is None:
                unresolved.append({
                    "doc": doc, "reason": "shareholder_table_without_company",
                    "snippet": holder,
                })
                continue
            target = subject

        _add_shareholder(target, holder)
        created.append(_organization(
            doc,
            name=holder,
            national_id=ident if ident and len(ident["text"]) == 11 else None,
            registration_number=_number(text, row, columns, "registration_number"),
        ))
    return created


# ---------- public entry point ----------

def _prose_segments(length: int, regions: list[Span]):
    start = 0
    for region_start, region_end in sorted(regions):
        if region_start > start:
            yield start, region_start
        start = max(start, region_end)
    if start < length:
        yield start, length


def extract(doc: str, text: str,
            tables: Sequence[Table] = ()) -> tuple[list[dict], list[dict]]:
    """Return (records, unresolved) for one document."""
    plans = list(_plan_tables(text, tables))
    views = [
        View(text, start, end)
        for start, end in _prose_segments(len(text), [p[0] for p in plans])
    ]

    mentions = [
        mention for view in views for mention in _prose_organizations(doc, view)
    ]
    for view in views:
        _prose_shareholders(view, [m for m in mentions if m.view is view])

    dates = (
        _first(view, pattern, 0, len(view.text))
        for pattern in _MEETING_DATES
        for view in views
    )
    date = next((d for d in dates if d), None)

    records = [mention.record for mention in mentions]
    unresolved: list[dict] = []
    for view in views:
        records.extend(_prose_people(doc, view, mentions, date, unresolved))
    for region, columns, rows in plans:
        if "shareholder" in columns:
            records.extend(_shareholder_table(
                doc, text, columns, rows, mentions, region[0], unresolved
            ))
        else:
            records.extend(_table_records(doc, text, columns, rows, mentions, date))

    records.sort(key=lambda r: (r["name"]["position"], r["type"]))
    return records, unresolved