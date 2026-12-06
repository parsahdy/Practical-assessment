"""Rule-based extraction of people, organizations and their relations.

Matching runs on a normalized view of the text; every extracted value is
sliced from the ORIGINAL text, so text[position:position+len] == value.

Parser contract: TAB is a cell boundary and NEWLINE a row/line boundary.
Both stop every name pattern, so a name never crosses a cell.

An organization name is accepted only with EVIDENCE: it is followed by a
national ID ("به شناسه ملی", "ش م", "شماره ملی"), follows a relation word
("نماینده", "بازرس", "سهامداران"), follows a label ("شرکت:"), is followed by
"نماد:", sits in a table column, or is a shareholder in a "holds shares"
sentence. A bare word such as "شرکت" in a sentence is never a company.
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
_TRIM = " \n\t:،,؛.-–()"
_RANK = {" ": 1, "\t": 2, "\n": 3}  # when separators collapse, the strongest wins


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
                if char == "\u200c" or char.isspace():
                    if char == "\t":
                        char = "\t"
                    elif char in "\r\n\v\f\u2028\u2029":
                        char = "\n"
                    else:
                        char = " "
                    if chars and chars[-1] in _RANK:
                        if _RANK[char] > _RANK[chars[-1]]:
                            chars[-1] = char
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
    return " ".join(View(value["text"]).text.split())


# ---------- vocabulary ----------

_LETTERS = r"[^\W\d_]+"
_TOKEN = re.compile(rf"[ ]*({_LETTERS})")

_ORG_START = {
    "شرکت", "موسسه", "بانک", "سازمان", "هلدینگ", "صندوق", "گروه", "بنیاد", "اتحادیه",
    "تعاونی", "بیمه", "کارگزاری", "سرمایه", "توسعه", "اعتبارسنجی", "مهندسین", "پرداز",
}
_HONORIFICS = {"آقای", "اقای", "آقا", "خانم", "آقایان", "بانوان"}
_ROLE_WORDS = {
    "رئیس", "رییس", "نایب", "نائب", "مدیرعامل", "مدیر", "عامل", "عضو", "منشی", "ناظر",
    "نظار", "دبیر", "سرپرست", "معاون", "قائم", "مقام", "بازرس", "حسابرس", "البدل",
    "اصلی", "هیئت", "هیات", "مدیره", "مجمع", "مشخصات",
}
_BREAK = {
    "به", "با", "در", "از", "که", "را", "است", "مورخ", "مورخه", "شماره", "شناسه", "نماد",
    "ثبت", "کد", "نمایندگی", "نماینده", "عنوان", "بعنوان", "سمت", "بسمت", "شد", "شدند",
    "گردید", "گردیدند", "انتخاب", "تعیین", "منصوب", "دارای", "دارنده", "مالک", "صاحب",
    "می", "نمی", "باشد", "خواهد", "بود", "شود", "شده", "برای", "جهت", "تا", "مطابق",
    "اعلام", "عبارتند", "شامل", "سهامدار", "سهامداران", "تصمیمات", "ذیل", "اتخاذ", "ش",
    "م", "ک", "هم", "نیز", "این", "آن", "همچنین", "طبق", "بر", "تغییرات", "آگهی",
} | _HONORIFICS
_BREAK_ORG = _BREAK | _ROLE_WORDS
_BREAK_PERSON = _BREAK | _ROLE_WORDS | _ORG_START | {"و"}
_FORBIDDEN = {
    "مذکور", "فوق", "مزبور", "معتبر", "بلامانع", "بررسی", "قرار", "مورد", "اساسنامه",
    "طرح", "مرتبط", "پذیرش", "تعداد", "صلاحیت", "های", "ها", "خود", "مادر", "براساس",
    "قانونی", "مجاز", "وی", "اساس", "منتهی", "سال", "یا", "محل",
}
_LABEL_WORDS = {"نماد", "کد", "شماره", "تاریخ", "موضوع", "ساعت", "شناسه", "نام", "سال",
                "وضعیت", "سرمایه", "تعالی", "بسمه"}

_FORM = r"(?:سهامی[ ]+(?:خاص|عام)|با[ ]+مسئولیت[ ]+محدود|مسئولیت[ ]+محدود)"
_FORM_RE = re.compile(rf"[ ]*{_FORM}")
_TRAIL_FORM = re.compile(rf"[ ]*(?:[()][ ]*{_FORM}[ ]*[()]|{_FORM})[ ]*$")

_INSPECTOR = r"(?:بازرس(?:[ ]+(?:اصلی|علی[ ]*البدل))?|حسابرس(?:[ ]+مستقل)?)"
_REP = r"(?:نمایندگی|نماینده)(?:[ ]+(?:از|طرف))*"
_MARK_BEFORE = re.compile(rf"(?:(?P<rep>{_REP})|(?P<role>{_INSPECTOR}))[ ]*$")
_MARK_AFTER = re.compile(
    rf"[ ]*(?:(?:(?:به[ ]+)?(?:عنوان|سمت)|بعنوان|بسمت)[ ]+)?(?P<role>{_INSPECTOR})(?![^\W\d_])"
)
_CONTEXT = re.compile(
    rf"(?<![^\W\d_])(?:(?P<rep>{_REP})|(?P<role>{_INSPECTOR}))[ ]+"
)

_ROLE_START = (
    r"(?:رئیس|رییس|نایب|نائب|مدیر[ ]*عامل|مدیر|عضو|قائم|بازرس|حسابرس|منشی|ناظر|نظار"
    r"|دبیر|سرپرست|معاون)"
)
_ROLE_NEXT = (
    r"(?:رئیس|رییس|نایب|نائب|مدیر[ ]*عامل|مدیره|مدیر|عامل|عضو|اصلی|علی[ ]*البدل|هیئت"
    r"|هیات|قائم|مقام|بازرس|منشی|ناظر|نظار|دبیر|سرپرست|معاون|مجمع)"
)
_ROLE_BODY = rf"{_ROLE_START}(?![^\W\d_])(?:[ ]+(?:و[ ]+)?{_ROLE_NEXT}(?![^\W\d_]))*"
_ROLE_AFTER_MARKER = re.compile(
    rf"(?:به[ ]*سمت|بسمت|به[ ]*عنوان|بعنوان)[ ]+(?P<v>{_ROLE_BODY})"
)
_ANY_ROLE = re.compile(rf"(?<![^\W\d_])(?P<v>{_ROLE_BODY})")
_HEADING_ROLE = re.compile(rf"(?:نام|مشخصات)[ ]+(?P<v>{_ROLE_BODY})")

_ID_LABEL = (
    r"(?:شناسه[ ]*ملی|شناسه|کد[ ]*ملی|شماره[ ]*ملی|ش[ ]*ملی|ک[ ]*ملی|ش[ ]*م|ک[ ]*م)"
)
_ID = re.compile(
    rf"(?:(?<![^\W\d_])(?P<label>(?:(?:با|به)[ ]+)?{_ID_LABEL})[ ]*:?[ ]*)?"
    rf"(?P<v>(?<!\d)\d{{10,11}}(?!\d))"
)
_NOT_AN_ID = re.compile(r"(?:ثبت|پیگیری|مجوز|تلفن|موبایل|پستی)[ ]*:?[ ]*$")

_HONORIFIC = re.compile(
    r"(?<![^\W\d_])(?:آقای|اقای|آقایان|آقا|خانم|بانوان)"
    r"(?:[ ]*/[ ]*(?:آقای|اقای|آقا|خانم))*(?![^\W\d_])"
)

_ORG_DETAILS = {
    "registration_number": re.compile(
        r"(?:شماره[ ]*ثبت|ثبت[ ]*شده[ ]*به[ ]*شماره)[ ]*:?[ ]*(?P<v>\d+)"
    ),
    "national_id": re.compile(r"شناسه[ ]*ملی[ ]*:?[ ]*(?P<v>(?<!\d)\d{11}(?!\d))"),
    "industry_code": re.compile(
        r"کد[ ]*(?:صنعت|آیسیک)(?:[ ]*\(?isic\)?)?[ ]*:?[ ]*(?P<v>\d+)", re.I
    ),
    "stock_symbol": re.compile(
        rf"نماد[ ]*:[ ]*(?:{_LETTERS}(?:[ ]+{_LETTERS})*[ ]*\)[ ]*)?(?P<v>{_LETTERS})"
    ),
}
_NAMAD_TAIL = re.compile(rf"[ ]*[-–][ ]*نماد[ ]*:[ ]*(?P<v>{_LETTERS})")

_KV_LABEL = re.compile(
    r"(?<![^\W\d_])(?P<label>نام[ ]*(?:شرکت|موسسه)|ناشر|شرکت|موسسه)[ ]*:[ ]*"
)
_VALUE = re.compile(rf"{_LETTERS}(?:[ ]+{_LETTERS})*")
_LABEL_AHEAD = re.compile(rf"{_LETTERS}(?:[ ]+{_LETTERS}){{0,3}}[ ]*:")
_LOOKAHEAD = re.compile(
    rf"[ ]*(?P<n>{_LETTERS}(?:[ ]+{_LETTERS})*)[ ]*(?:[()][ ]*(?P<s>{_LETTERS}))?"
)

_HOLDS = re.compile(
    r"[ ]*(?:که[ ]+)?(?:دارای|دارنده|مالک|صاحب)[ ]+(?:[\d.,/٪%]+[ ]*)?"
    r"(?:درصد[ ]+)?(?:از[ ]+)?(?:کل[ ]+)?سهام[ ]*"
)
_LIST_HEAD = re.compile(r"سهامداران(?:[ ]+عمده)?[ ]*")
_LIST_INTRO = re.compile(
    r"[ ]*(?:(?:عبارتند|عبارت[ ]+است)[ ]+از|به[ ]+شرح(?:[ ]+(?:ذیل|زیر))?"
    r"(?:[ ]+می[ ]*باشد)?|شامل)?[ ]*:?[ ]*"
)
_LIST_SEP = re.compile(r"[ ]*(?:[،,؛;]|و(?![^\W\d_]))?[ ]*")

_LEGAL_PREFIX = re.compile(
    r"(?:شرکت|موسسه|بانک|سازمان|هلدینگ|صندوق|گروه|بنیاد|سرمایه[ ]*گذاری|توسعه"
    r"|کارگزاری|بیمه|تعاونی|مجتمع)(?!\w)"
)

_DATE = (
    r"(?P<v>(?<!\d)(?:1[34]\d{2}[ \t]*/[ \t]*\d{1,2}[ \t]*/[ \t]*\d{1,2}"
    r"|\d{1,2}[ \t]*/[ \t]*\d{1,2}[ \t]*/[ \t]*1[34]\d{2})(?!\d))"
)
_MEETING_DATES = (  # ordered by priority: the board meeting comes first
    re.compile(rf"هی(?:ئ|ا)ت[ ]*مدیره[ \t]*مورخه?[ \t]*:?[ \t]*{_DATE}"),
    re.compile(rf"(?:صورت[ ]*جلسه|مصوبه|جلسه|مجمع)[^.\n]{{0,80}}?مورخه?[ \t]*:?[ \t]*{_DATE}"),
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
    return {"doc": doc, "type": "person", **{f: values.get(f) for f in _PERSON_FIELDS}}


def _organization(doc: str, **values) -> dict:
    return {
        "doc": doc, "type": "organization",
        **{f: values.get(f) for f in _ORG_FIELDS},
        "shareholders": [],  # companies that hold shares (kept for compatibility)
        "relations": [],     # every relation to another organization
    }


def _add_relation(record: dict, kind: str, role: dict | None, other: dict,
                  national_id: dict | None = None) -> None:
    """kind: shareholder | inspector | auditor. `role` is the verbatim role text."""
    key = (kind, _key(other))
    if all((item["kind"], _key(item["organization"])) != key for item in record["relations"]):
        record["relations"].append({
            "kind": kind, "role": role, "organization": other, "national_id": national_id,
        })


def _add_shareholder(record: dict, holder: dict, ident: dict | None = None) -> None:
    if all(_key(item) != _key(holder) for item in record["shareholders"]):
        record["shareholders"].append(holder)
    _add_relation(record, "shareholder", None, holder, ident)


# ---------- words and names ----------

Word = tuple[str, int, int]  # (word, start, end) in normalized offsets


_TOKEN_WRAP = re.compile(rf"[ ]*(\n?)[ ]*({_LETTERS})")


def _walk_forward(view: View, pos: int, breaks: set, limit: int = 8,
                  wrap: bool = False) -> list[Word]:
    """Words that follow `pos` up to the first break. With `wrap`, one line break is allowed."""
    words: list[Word] = []
    while len(words) < limit:
        if wrap:
            match = _TOKEN_WRAP.match(view.text, pos)
            crossed, group = bool(match and match.group(1)), 2
        else:
            match = _TOKEN.match(view.text, pos)
            crossed, group = False, 1
        if not match:
            break
        word = match.group(group)
        if word in breaks:
            break
        if crossed and (word in _LABEL_WORDS
                        or _LABEL_AHEAD.match(view.text, match.start(group))):
            break  # a new line that starts a label is not the rest of the name
        if word == "و":  # "A و B": a new entity starts after "و", the name ends
            following = _TOKEN.match(view.text, match.end())
            if not following or following.group(1) in (_ORG_START | _HONORIFICS):
                break
        words.append((word, match.start(group), match.end(group)))
        pos = match.end()
    return words


def _words_before(view: View, pos: int, limit: int, breaks: set,
                  join_and: bool) -> list[Word]:
    """Words that end right before `pos` on the same segment, in reading order."""
    seg = max(view.text.rfind("\n", 0, pos), view.text.rfind("\t", 0, pos)) + 1
    if not view.text[seg:pos].strip() and seg > 0 and view.text[seg - 1] == "\t":
        # the label/ID sits alone in its cell: the name is in the cell before it
        pos = seg - 1
        seg = max(view.text.rfind("\n", 0, pos), view.text.rfind("\t", 0, pos)) + 1
    before = _TRAIL_FORM.sub("", view.text[seg:pos])
    cursor = len(before)
    found: list[Word] = []
    for match in reversed(list(re.finditer(_LETTERS, before))):
        if before[match.end():cursor].strip(" "):
            break  # punctuation or digits in between
        word = match.group()
        if word in breaks:
            break
        if word == "و":
            if not join_and or not found or found[0][0] in (_ORG_START | _HONORIFICS):
                break
        found.insert(0, (word, seg + match.start(), seg + match.end()))
        cursor = match.start()
        if len(found) == limit:
            break
    return found


def _valid_name(words: list[Word], typed: bool = False) -> bool:
    texts = [w[0] for w in words]
    if len(texts) < (1 if typed else 2) or len(texts) > 10:
        return False
    if any(t in _FORBIDDEN for t in texts):
        return False
    if all(t in _ORG_START for t in texts):
        return False
    return not (texts[0] == "سازمان" and texts[1:2] == ["بورس"])  # the regulator


def _trim_org(words: list[Word], strict: bool) -> tuple[list[Word], bool] | None:
    """Start at the first organization word; drop the legal form after "شرکت"."""
    starts = [i for i, w in enumerate(words) if w[0] in _ORG_START]
    if starts:
        words = words[starts[0]:]
    elif strict:
        return None
    typed = False
    if (len(words) >= 3 and words[0][0] == "شرکت" and words[1][0] == "سهامی"
            and words[2][0] in {"خاص", "عام"}):
        words, typed = words[3:], True
    return (words, typed) if words and _valid_name(words, typed) else None


def _org_before(view: View, pos: int, strict: bool = True) -> list[Word] | None:
    words = _words_before(view, pos, 10, _BREAK_ORG, join_and=True)
    result = _trim_org(words, strict)
    return result[0] if result else None


def _org_after(view: View, pos: int, strict: bool = True) -> list[Word] | None:
    words = _walk_forward(view, pos, _BREAK_ORG, wrap=True)
    if words and words[0][0] == "شرکت":
        form = _FORM_RE.match(view.text, words[0][2])
        if form:
            words = _walk_forward(view, form.end(), _BREAK_ORG, wrap=True)
            return words if words and _valid_name(words, True) else None
    if not words or (strict and words[0][0] not in _ORG_START):
        return None
    return words if _valid_name(words) else None


def _person_before(view: View, pos: int) -> list[Word] | None:
    words = _words_before(view, pos, 5, _BREAK_PERSON, join_and=False)
    half = len(words) // 2
    if len(words) % 2 == 0 and half and [w[0] for w in words[:half]] == [w[0] for w in words[half:]]:
        words = words[half:]  # a name repeated in two cells
    return words if 2 <= len(words) <= 5 and not any(w[0] in _FORBIDDEN for w in words) else None


def _span(words: list[Word]) -> Span:
    return words[0][1], words[-1][2]


# ---------- organization mentions in running text ----------

@dataclass(eq=False)
class Mention:
    record: dict
    view: View
    start: int            # normalized offsets of the name
    end: int
    marker: str | None    # represented | inspector | auditor | shareholder
    primary: bool         # a candidate for "the company this document is about"
    role: dict | None = None
    kind: str | None = None


def _id_matches(view: View):
    for match in _ID.finditer(view.text):
        before = view.text[max(0, match.start() - 14):match.start()]
        digits = match.group("v")
        if _NOT_AN_ID.search(before) or digits.startswith("09"):
            continue
        yield match


def _marker(view: View, start: int, end: int):
    """(marker, role value, kind) from the words around a name."""
    before = _MARK_BEFORE.search(view.text, max(0, start - 40), start)
    after = _MARK_AFTER.match(view.text, end)
    found = before if (before and (before.group("rep") or before.group("role"))) else after
    if found is None:
        return None, None, None
    if "rep" in found.groupdict() and found.group("rep"):
        return "represented", None, None
    role = view.value(*found.span("role"))
    return ("auditor" if role["text"].startswith("حسابرس") else "inspector"), role, None


def _details(view: View, start: int, end: int) -> dict:
    return {f: _first(view, p, start, end) for f, p in _ORG_DETAILS.items()}


def _make_mentions(doc: str, view: View, unresolved: list) -> list[Mention]:
    mentions: dict[int, Mention] = {}

    def add(words: list[Word], marker=None, primary=False, role=None, kind=None,
            **fields) -> Mention:
        start, end = _span(words)
        if start in mentions:
            return mentions[start]
        record = _organization(doc, name=view.value(start, end), **fields)
        mentions[start] = Mention(record, view, start, end, marker, primary, role, kind)
        return mentions[start]

    # 1. a national ID right after the name: the strongest evidence
    for match in _id_matches(view):
        if len(match.group("v")) != 11:
            continue
        labelled = match.group("label") is not None
        words = _org_before(view, match.start(), strict=not labelled)
        if words is None:
            if labelled:
                unresolved.append({"doc": doc, "reason": "org_id_without_name",
                    "snippet": view.value(max(0, match.start() - 60), match.end())})
            continue
        marker, role, _ = _marker(view, words[0][1], match.end())
        kind = None if role is None else ("auditor" if role["text"].startswith("حسابرس") else "inspector")
        fields = _details(view, match.end(), min(len(view.text), match.end() + 120))
        fields["national_id"] = view.value(*match.span("v"))
        add(words, marker, marker is None, role, kind, **fields)

    # 2. "<name> - نماد: <symbol>" (headline of an announcement)
    for match in _NAMAD_TAIL.finditer(view.text):
        words = _org_before(view, match.start(), strict=True)
        if words:
            add(words, None, True, stock_symbol=view.value(*match.span("v")))

    # 3. "label: name" blocks, also when the value is on a following line
    for match in _KV_LABEL.finditer(view.text):
        words, symbol = _label_value(view, match.end())
        if words is None:
            unresolved.append({"doc": doc, "reason": "company_label_without_value",
                               "snippet": view.value(match.start(), match.end())})
            continue
        following = _KV_LABEL.search(view.text, match.end())
        stop = min(following.start() if following else len(view.text), match.end() + 500)
        fields = _details(view, match.end(), stop)
        fields["stock_symbol"] = fields["stock_symbol"] or symbol
        add(words, None, True, **fields)

    # 4. relation words: "نماینده <شرکت>", "بازرس اصلی <شرکت>"
    for match in _CONTEXT.finditer(view.text):
        words = _org_after(view, match.end(), strict=True)
        if not words:
            continue
        if match.group("rep"):
            add(words, "represented")
        else:
            role = view.value(*match.span("role"))
            add(words, "auditor" if role["text"].startswith("حسابرس") else "inspector",
                role=role, kind="auditor" if role["text"].startswith("حسابرس") else "inspector")

    return sorted(mentions.values(), key=lambda m: m.start)


def _label_value(view: View, pos: int):
    """Words after a "شرکت:" label; look at the next lines when it is empty."""
    value = _VALUE.match(view.text, pos)
    if value:
        words: list[Word] = []
        for token in re.finditer(_LETTERS, view.text[value.start():value.end()]):
            start = value.start() + token.start()
            if words and _LABEL_AHEAD.match(view.text, start):
                break
            words.append((token.group(), start, value.start() + token.end()))
        return (words, None) if _valid_name(words, typed=True) else (None, None)
    if view.text[pos:pos + 1] not in ("\n", ""):
        return None, None
    cursor = pos + 1
    for _ in range(8):
        if cursor >= len(view.text):
            break
        end = view.text.find("\n", cursor)
        end = len(view.text) if end < 0 else end
        match = _LOOKAHEAD.match(view.text, cursor)
        line = view.text[cursor:end]
        if match and ":" not in line and "\t" not in line:
            words = [(t.group(), match.start("n") + t.start(), match.start("n") + t.end())
                     for t in re.finditer(_LETTERS, match.group("n"))]
            if len(words) >= 2 and words[0][0] not in _LABEL_WORDS and _valid_name(words, True):
                symbol = view.value(*match.span("s")) if match.group("s") else None
                return words, symbol
        cursor = end + 1
    return None, None


def _prose_shareholders(doc: str, view: View, mentions: list[Mention]) -> None:
    """Shareholder sentences and lists. Their names are accepted by their pattern."""
    def mention_for(words: list[Word]) -> Mention:
        start, end = _span(words)
        for m in mentions:
            if m.view is view and m.start == start:
                return m
        m = Mention(_organization(doc, name=view.value(start, end)), view, start, end,
                    "shareholder", False)
        mentions.append(m)
        return m

    for match in _HOLDS.finditer(view.text):  # "<A> دارای ۲۰ درصد از سهام <B>"
        holder = _org_before(view, match.start())
        target = _org_after(view, match.end())
        if holder and target:
            _add_shareholder(mention_for(target).record, mention_for(holder).record["name"])

    for head in _LIST_HEAD.finditer(view.text):  # "سهامداران <B> عبارتند از: <A1>، <A2>"
        target = _org_after(view, head.end())
        if not target:
            continue
        record = mention_for(target).record
        pos = _LIST_INTRO.match(view.text, target[-1][2]).end()
        while True:
            member = _org_after(view, pos)
            if not member:
                break
            _add_shareholder(record, mention_for(member).record["name"])
            pos = _LIST_SEP.match(view.text, member[-1][2]).end()


def _subject(mentions: list[Mention], position: int) -> Mention | None:
    """The company the document (or the part around `position`) is about."""
    pool = [m for m in mentions if m.primary] or [m for m in mentions if m.marker is None]
    before = [m for m in pool if m.record["name"]["position"] <= position]
    return (before[-1] if before else pool[0]) if pool else None


# ---------- people in running text ----------

def _context_role(view: View, pos: int) -> dict | None:
    """Role named by a heading right before a flattened table ("نام مدیرعامل")."""
    base = max(0, pos - 400)
    last = None
    for match in _HEADING_ROLE.finditer(view.text, base, pos):
        last = match
    return view.value(*last.span("v")) if last else None


def _prose_people(doc: str, view: View, mentions: list[Mention], date: dict | None,
                  unresolved: list) -> list[dict]:
    people: list[tuple[list[Word], Span | None, int]] = []

    for match in _id_matches(view):  # person anchored by a 10-digit national code
        if len(match.group("v")) != 10:
            continue
        words = _person_before(view, match.start())
        if words is None:
            if match.group("label"):
                unresolved.append({"doc": doc, "reason": "person_id_without_name",
                    "snippet": view.value(max(0, match.start() - 60), match.end())})
            continue
        people.append((words, match.span("v"), match.end()))

    taken = [_span(w) for w, _, _ in people]
    colon = re.compile(r"[ ]*:?")
    for honorific in _HONORIFIC.finditer(view.text):  # "آقای/خانم <name>"
        pos = colon.match(view.text, honorific.end()).end()
        words = _walk_forward(view, pos, _BREAK_PERSON, 5)
        if not 2 <= len(words) <= 5 or any(w[0] in _FORBIDDEN for w in words):
            unresolved.append({
                "doc": doc, "reason": "name_not_found",
                "snippet": view.value(honorific.start(), min(len(view.text), honorific.start() + 80)),
            })
            continue
        start, end = _span(words)
        if any(s < end and start < e for s, e in taken):
            continue  # already found through its national code
        taken.append((start, end))
        people.append((words, None, end))

    people.sort(key=lambda p: p[0][0][1])

    ends, roles = [], []
    for index, (words, id_span, id_end) in enumerate(people):
        following = people[index + 1][0][0][1] if index + 1 < len(people) else len(view.text)
        end = min(following, id_end + 300)
        ends.append(end)
        roles.append(_first(view, _ROLE_AFTER_MARKER, id_end, end)
                     or _first(view, _ANY_ROLE, id_end, end))
    # "A ... و B ... به عنوان ناظر": a role stated once for several people
    for index in range(len(people) - 2, -1, -1):
        if roles[index] is None and roles[index + 1] is not None:
            if people[index + 1][0][0][1] - people[index][2] < 400:
                roles[index] = roles[index + 1]

    records = []
    for index, (words, id_span, id_end) in enumerate(people):
        name = view.value(*_span(words))
        represented = next(
            (m.record["name"] for m in mentions
             if m.view is view and m.marker == "represented" and id_end <= m.start < ends[index]),
            None,
        )
        subject = _subject(mentions, name["position"])
        records.append(_person(
            doc,
            name=name,
            national_id=view.value(*id_span) if id_span else None,
            role=roles[index] or _context_role(view, words[0][1]),
            appointment_date=date,
            organization=subject.record["name"] if subject else None,
            represented_organization=represented,
        ))
    return records

    taken = [_span(w) for w, _, _ in people]
    for honorific in _HONORIFIC.finditer(view.text):  # "آقای/خانم <name>"
        pos = re.compile(r"[ ]*:?").match(view.text, honorific.end()).end()
        words = _walk_forward(view, pos, _BREAK_PERSON, 5)
        if not 2 <= len(words) <= 5 or any(w[0] in _FORBIDDEN for w in words):
            unresolved.append({
                "doc": doc, "reason": "name_not_found",
                "snippet": view.value(honorific.start(), min(len(view.text), honorific.start() + 80)),
            })
            continue
        start, end = _span(words)
        if any(s < end and start < e for s, e in taken):
            continue  # already found through its national code
        taken.append((start, end))
        people.append((words, None, end))

    people.sort(key=lambda p: p[0][0][1])
    records = []
    for index, (words, id_span, id_end) in enumerate(people):
        following = people[index + 1][0][0][1] if index + 1 < len(people) else len(view.text)
        end = min(following, id_end + 300)
        name = view.value(*_span(words))
        represented = next(
            (m.record["name"] for m in mentions
             if m.view is view and m.marker == "represented" and id_end <= m.start < end),
            None,
        )
        subject = _subject(mentions, name["position"])
        records.append(_person(
            doc,
            name=name,
            national_id=view.value(*id_span) if id_span else None,
            role=(_first(view, _ROLE_AFTER_MARKER, id_end, end)
                  or _first(view, _ANY_ROLE, id_end, end)
                  or _context_role(view, words[0][1])),
            appointment_date=date,
            organization=subject.record["name"] if subject else None,
            represented_organization=represented,
        ))
    return records


# ---------- tables ----------

def _column_field(header: str) -> str | None:
    """Map a header (normalized, without whitespace) to a field. Order matters."""
    if not header or len(header) > 60:
        return None
    if "بیشاز" in header:
        return "over_three_companies_non_executive" if ("3" in header or "سه" in header) \
            else "multi_company_executive"
    if "سهامدار" in header and not any(w in header for w in ("ملی", "ثبت", "درصد", "تعداد", "کد")):
        return "shareholder"
    if "سهام" in header and "تعداد" in header:
        return "share_count"
    if "درصد" in header and ("سهام" in header or "مالکیت" in header):
        return "share_percent"
    if "ملی" in header and "ثبت" in header:
        return "member_id"
    if "کدملی" in header or "شمارهملی" in header:
        return "national_id"
    if "شناسهملی" in header:
        return "org_national_id"
    if "شمارهثبت" in header:
        return "registration_number"
    old = "قدیم" in header or "قبلی" in header
    if "نماینده" in header:
        return "previous_representative" if old else "representative"
    if header.startswith("نام") and "حقیقی" not in header and "حقوقی" not in header and any(
        r in header for r in ("مدیرعامل", "رئیس", "رییس", "بازرس", "عضو")
    ):
        return "name"  # e.g. "نام مدیرعامل": the header also names the role
    if "عضو" in header and "نام" in header:
        return "old_member" if old else "member"
    if header == "نام" or "نامونامخانوادگی" in header:
        return "name"
    if header in {"شرکت", "نامشرکت", "سازمان", "نامسازمان"}:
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
        if len(columns) >= 2 or set(columns) == {"shareholder"}:
            return number, columns
    return None


def _plan_tables(text: str, tables: Sequence[Table]):
    """Yield (region, columns, data_rows, header_row) for every table we understand."""
    previous = None  # (columns, width), for tables continued on the next page
    for table in tables:
        rows = [row for row in table if row]
        if not rows:
            continue
        header = _find_header(text, rows)
        if header:
            number, columns = header
            previous = columns, len(rows[number])
            first, data, header_row = number, rows[number + 1:], rows[number]
        elif previous and len(rows[0]) == previous[1]:
            columns, first, data, header_row = previous[0], 0, rows, None
        else:
            continue  # unknown table: its cells are read as running text
        yield (rows[first][0][0], rows[-1][-1][1]), columns, data, header_row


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


def _implied_role(text: str, header_row: Row | None, columns: dict) -> dict | None:
    """The role named inside a header such as "نام مدیرعامل"."""
    if header_row is None or "name" not in columns or columns["name"] >= len(header_row):
        return None
    view = View(text, *header_row[columns["name"]])
    match = _ANY_ROLE.search(view.text)
    return view.value(*match.span("v")) if match else None


def _table_records(doc: str, text: str, columns: dict, rows: Sequence[Row],
                   header_row: Row | None, mentions: list[Mention], date: dict | None):
    implied = _implied_role(text, header_row, columns)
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
                doc, name=member,
                national_id=member_id if id_length == 11 else None,
                registration_number=member_id if id_length != 11 else None,
            )
            old_member = _as_name(get("old_member"), digits_allowed=True)
            if old_member:
                yield _organization(doc, name=old_member)

        organization = _as_name(get("organization"), digits_allowed=True)
        if organization:
            yield _organization(
                doc, name=organization,
                registration_number=number("registration_number"),
                national_id=number("org_national_id"),
                industry_code=number("industry_code"),
                stock_symbol=get("stock_symbol"),
            )
        subject = _subject(mentions, row[0][0])
        employer = organization or (subject.record["name"] if subject else None)

        candidates = [
            ("representative", _as_name(get("representative"))),
            ("member", _as_name(member) if member_is_person else None),
            ("name", _as_name(get("name"))),
            ("previous_representative", _as_name(get("previous_representative"))),
        ]
        people = [(column, name) for column, name in candidates if name]
        for rank, (column, name) in enumerate(people):
            details = {}
            if rank == 0:  # the first valid name owns the row's id, role and flags
                details = {
                    "national_id": number("national_id")
                    or (member_id if member_is_person else None),
                    "role": get("role") or implied,
                    "appointment_date": get("appointment_date") or date,
                    "multi_company_executive": get("multi_company_executive"),
                    "over_three_companies_non_executive": get(
                        "over_three_companies_non_executive"
                    ),
                }
            record = _person(doc, name=name, organization=employer,
                             represented_organization=represented, **details)
            record["source_column"] = column
            yield record


def _holder_kind(name: dict, ident: dict | None) -> str:
    """legal (a company), person, or unknown."""
    length = len(ident["text"]) if ident else 0
    if length == 11 or _LEGAL_PREFIX.match(View(name["text"]).text):
        return "legal"
    return "person" if length == 10 else "unknown"


def _shareholder_table(doc: str, text: str, columns: dict, rows: Sequence[Row],
                       mentions: list[Mention], region_start: int,
                       unresolved: list) -> list[dict]:
    created: list[dict] = []
    targets: dict[str, dict] = {}
    subject: dict | None = None
    looked_up = False

    for row in rows:
        if _find_header(text, [row]):
            continue
        holder = _as_name(_cell(text, row, columns, "shareholder"), digits_allowed=True)
        if holder is None:
            continue
        ident = (_number(text, row, columns, "org_national_id")
                 or _number(text, row, columns, "national_id")
                 or _number(text, row, columns, "member_id"))
        kind = _holder_kind(holder, ident)
        if kind == "person":
            continue
        if kind == "unknown":
            unresolved.append({"doc": doc, "reason": "shareholder_type_unknown",
                               "snippet": holder})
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
                found = _subject(mentions, region_start)
                subject = found.record if found else None
                looked_up = True
            if subject is None:
                unresolved.append({"doc": doc, "reason": "shareholder_table_without_company",
                                   "snippet": holder})
                continue
            target = subject

        holder_id = ident if ident and len(ident["text"]) == 11 else None
        _add_shareholder(target, holder, holder_id)
        created.append(_organization(
            doc, name=holder, national_id=holder_id,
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
    unresolved: list[dict] = []

    mentions: list[Mention] = []
    for view in views:
        mentions.extend(_make_mentions(doc, view, unresolved))
    for view in views:
        _prose_shareholders(doc, view, mentions)
    mentions.sort(key=lambda m: m.record["name"]["position"])

    # inspector / auditor relations belong to the company the document is about
    for mention in mentions:
        if mention.kind:
            subject = _subject(mentions, mention.record["name"]["position"])
            if subject is not None and subject is not mention:
                _add_relation(subject.record, mention.kind, mention.role,
                              mention.record["name"], mention.record["national_id"])

    dates = (_first(view, pattern, 0, len(view.text))
             for pattern in _MEETING_DATES for view in views)
    date = next((d for d in dates if d), None)

    records = [mention.record for mention in mentions]
    prose_people: list[dict] = []
    for view in views:
        prose_people.extend(_prose_people(doc, view, mentions, date, unresolved))

    table_records: list[dict] = []
    for region, columns, rows, header_row in plans:
        if "shareholder" in columns:
            table_records.extend(_shareholder_table(
                doc, text, columns, rows, mentions, region[0], unresolved))
        else:
            table_records.extend(_table_records(
                doc, text, columns, rows, header_row, mentions, date))

    def squashed(record: dict) -> str:
        return "".join(_key(record["name"]).split())

    # a template line without a code is dropped when the same person appears with one
    known = {squashed(r) for r in prose_people + table_records
             if r["type"] == "person" and r["national_id"]}
    records.extend(r for r in prose_people
                   if r["national_id"] or squashed(r) not in known)
    records.extend(table_records)

    records.sort(key=lambda r: (r["name"]["position"], r["type"]))
    return records, unresolved