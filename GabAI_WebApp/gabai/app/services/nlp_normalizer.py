"""Filipino/Tagalog & English spoken-answer normalizer for senior citizen input.

Strictly deterministic by default: cleans speech-to-text phrasing and converts
spoken dates/numbers into editable confirmation candidates WITHOUT inventing
any missing information.
"""

from dataclasses import dataclass
from datetime import date
import re
from typing import Any, Optional


MONTH_MAP = {
    "january": 1, "jan": 1,
    "february": 2, "feb": 2,
    "march": 3, "mar": 3,
    "april": 4, "apr": 4,
    "may": 5,
    "june": 6, "jun": 6,
    "july": 7, "jul": 7,
    "august": 8, "aug": 8,
    "september": 9, "sep": 9, "sept": 9,
    "october": 10, "oct": 10,
    "november": 11, "nov": 11,
    "december": 12, "dec": 12,
    "enero": 1,
    "pebrero": 2, "febrero": 2,
    "marso": 3,
    "abril": 4,
    "mayo": 5,
    "hunyo": 6,
    "hulyo": 7,
    "agosto": 8,
    "setyembre": 9, "septiyembre": 9,
    "oktubre": 10,
    "nobyembre": 11,
    "disyembre": 12,
}

WORD_DIGITS = {
    "zero": "0", "sero": "0", "wala": "0",
    "one": "1", "isa": "1", "uno": "1",
    "two": "2", "dalawa": "2", "dos": "2",
    "three": "3", "tatlo": "3", "tres": "3",
    "four": "4", "apat": "4", "kwatro": "4", "kuwatro": "4",
    "five": "5", "lima": "5", "singko": "5",
    "six": "6", "anim": "6", "sais": "6",
    "seven": "7", "pito": "7", "syete": "7", "siyete": "7",
    "eight": "8", "walo": "8", "otso": "8",
    "nine": "9", "siyam": "9", "nuwebe": "9",
    "ten": "10", "sampu": "10",
}

LEAD_PHRASES = [
    r"^(?:magandang\s+(?:araw|umaga|hapon|gabi)\s*(?:po)?[\s,]*)",
    r"^(?:ang\s+(?:buong\s+)?pangalan\s+(?:ko|niya|nya)\s+ay\s+)",
    r"^(?:ang\s+sagot\s+ko\s+ay\s+)",
    r"^(?:ako\s+ay\s+si\s+)",
    r"^(?:ako\s+po\s+ay\s+si\s+)",
    r"^(?:ako\s+si\s+)",
    r"^(?:si\s+)",
    r"^(?:sa\s+)",
    r"^(?:my\s+name\s+is\s+)",
    r"^(?:i\s+am\s+)",
    r"^(?:it\s+is\s+)",
]

POLITE_TAIL = r"(?:\s+(?:po|opo|ho|oho))+[\.\!\?]*$"


@dataclass
class NormalizationResult:
    raw_text: str
    normalized_text: str
    confidence: str
    needs_confirmation: bool
    note_fil: str
    note_en: str


def _strip_polite_fillers(text: str) -> str:
    cleaned = re.sub(r"\s+", " ", text.strip())
    for pattern in LEAD_PHRASES:
        cleaned = re.sub(pattern, "", cleaned, flags=re.IGNORECASE).strip()
    cleaned = re.sub(POLITE_TAIL, "", cleaned, flags=re.IGNORECASE).strip()
    cleaned = re.sub(r"\s+(?:po|opo)\s+", " ", cleaned, flags=re.IGNORECASE).strip()
    return cleaned


def _title_case_preserving_particles(text: str) -> str:
    lower_particles = {"ng", "sa", "at", "ni", "de", "del", "dela", "la", "las", "los", "y"}
    words = text.split()
    out = []
    for i, w in enumerate(words):
        lw = w.lower()
        if i > 0 and lw in lower_particles:
            out.append(lw)
        elif re.match(r"^[ivx]+$", lw) and len(lw) <= 4:
            out.append(lw.upper())
        else:
            out.append(w.capitalize())
    return " ".join(out)


_SPOKEN_COMMA = re.compile(r"\b(?:comma|coma|koma|kuwit)\b", re.IGNORECASE)

_ADDR_SEGMENT_AFTER = {
    "street", "st", "ave", "avenue", "road", "rd", "drive", "dr", "lane", "ln",
    "blvd", "boulevard", "subdivision", "subd", "city", "municipality", "municipal",
}
_ADDR_SEGMENT_BEFORE = {
    "barangay", "brgy", "bgy", "purok", "sitio", "lungsod", "bayan", "munisipyo",
}
_ADDR_STREET_AFTER = {
    "street", "st", "ave", "avenue", "road", "rd", "drive", "dr", "lane", "ln",
    "blvd", "boulevard", "subdivision", "subd",
}

_PH_CITIES = {
    "agoncillo", "alitagtag", "balayan", "balete", "bauan", "calaca", "calatagan",
    "cuenca", "ibaan", "laurel", "lemery", "lian", "lobo", "mabini", "malvar",
    "mataasnakahoy", "nasugbu", "padre garcia", "rosario", "san jose", "san juan",
    "san luis", "san nicolas", "san pascual", "santa teresita", "santo tomas",
    "sto tomas", "taal", "talisay", "tanauan", "taysan", "tingloy", "tuy", "lipa",
    "batangas city", "lipa city", "tanauan city",
    "manila", "quezon city", "caloocan", "pasig", "makati", "taguig", "cebu city",
    "davao city", "iloilo city", "bacolod", "cagayan de oro", "zamboanga city",
    "baguio", "naga", "legazpi", "lucena", "calamba", "santa rosa", "binan",
    "cabuyao", "san pablo", "antipolo", "marikina", "paranaque", "las pinas",
    "muntinlupa", "mandaluyong", "pasay", "valenzuela", "malabon", "navotas",
    "mandaue", "lapu-lapu", "general santos", "butuan", "iligan", "tarlac city",
    "angeles", "olongapo", "dagupan", "urdaneta", "tuguegarao", "cabanatuan",
    "san fernando", "malolos", "meycauayan", "baliwag", "gapan", "cauayan",
}

_PH_PROVINCES = {
    "abra", "agusan del norte", "agusan del sur", "aklan", "albay", "antique",
    "apayao", "aurora", "basilan", "bataan", "batanes", "batangas", "benguet",
    "biliran", "bohol", "bukidnon", "bulacan", "cagayan", "camarines norte",
    "camarines sur", "camiguin", "capiz", "catanduanes", "cavite", "cebu",
    "cotabato", "davao de oro", "davao del norte", "davao del sur",
    "davao occidental", "davao oriental", "dinagat islands", "eastern samar",
    "guimaras", "ifugao", "ilocos norte", "ilocos sur", "iloilo", "isabela",
    "kalinga", "la union", "laguna", "lanao del norte", "lanao del sur", "leyte",
    "maguindanao", "marinduque", "masbate", "misamis occidental",
    "misamis oriental", "mountain province", "negros occidental",
    "negros oriental", "northern samar", "nueva ecija", "nueva vizcaya",
    "occidental mindoro", "oriental mindoro", "palawan", "pampanga", "pangasinan",
    "quezon", "quirino", "rizal", "romblon", "samar", "sarangani", "siquijor",
    "sorsogon", "south cotabato", "southern leyte", "sultan kudarat", "sulu",
    "surigao del norte", "surigao del sur", "tarlac", "tawi-tawi", "zambales",
    "zamboanga del norte", "zamboanga del sur", "zamboanga sibugay",
    "metro manila", "ncr", "philippines", "pilipinas",
}


def _addr_core(token: str) -> str:
    return token.strip(",. ;:()").lower()


def format_ph_address(text: str) -> str:
    """Format a spoken Philippine address into comma-separated segments.

    Handles spoken punctuation ("comma"/"koma"), street/barangay/city/province
    segment markers, and trailing Province detection, then collapses duplicate
    commas and extra whitespace. Returns the original text unchanged if it does
    not look like an address.
    """
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    if not s:
        return ""
    s = _SPOKEN_COMMA.sub(",", s)

    tokens: list[str] = []
    for tok in s.split(" "):
        if not tok:
            continue
        core = _addr_core(tok)
        if core in _ADDR_SEGMENT_BEFORE and tokens and tokens[-1] != ",":
            tokens.append(",")
        tokens.append(tok)
        if core in _ADDR_SEGMENT_AFTER and tokens[-1] != ",":
            tokens.append(",")

    def word_positions() -> list[int]:
        return [i for i, t in enumerate(tokens) if t != ","]

    wps = word_positions()
    city_start = None
    for size in (3, 2, 1):
        for start in range(len(wps) - size + 1):
            sel = wps[start:start + size]
            phrase = " ".join(_addr_core(tokens[i]) for i in sel)
            if phrase in _PH_CITIES:
                prev = tokens[sel[0] - 1] if sel[0] > 0 else None
                if prev is not None and _addr_core(prev) in _ADDR_SEGMENT_BEFORE:
                    continue
                nxt = tokens[sel[-1] + 1] if sel[-1] + 1 < len(tokens) else None
                if nxt is not None and _addr_core(nxt) in _ADDR_STREET_AFTER:
                    continue
                city_start = sel[0]
                break
        if city_start is not None:
            break

    if city_start is not None and city_start > 0 and tokens[city_start - 1] != ",":
        tokens.insert(city_start, ",")

    wps = word_positions()
    prov_start = None
    for size in (3, 2, 1):
        if len(wps) < size:
            continue
        sel = wps[-size:]
        phrase = " ".join(_addr_core(tokens[i]) for i in sel)
        if phrase in _PH_PROVINCES:
            prov_start = sel[0]
            break

    if prov_start is not None and prov_start > 0 and tokens[prov_start - 1] != ",":
        tokens.insert(prov_start, ",")

    out = " ".join(tokens)
    out = re.sub(r"\s*,\s*", ", ", out)
    out = re.sub(r"(?:,\s*)+", ", ", out)
    out = re.sub(r"\s+", " ", out).strip(" ,")
    return out



_EN_NUMBER_WORDS = {
    "zero": 0, "oh": 0,
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60,
    "seventy": 70, "eighty": 80, "ninety": 90,
}
_EN_NUMBER_SCALES = {"hundred": 100, "thousand": 1000}

_TL_NUMBER_WORDS = {
    "wala": 0, "sero": 0,
    "isa": 1, "uno": 1, "isang": 1, "una": 1,
    "dalawa": 2, "dos": 2, "dalawang": 2, "ikalawa": 2,
    "tatlo": 3, "tres": 3, "tatlong": 3, "ikatlo": 3,
    "apat": 4, "kwatro": 4, "kuwatro": 4, "ikaapat": 4,
    "lima": 5, "singko": 5, "limang": 5, "ikalima": 5,
    "anim": 6, "sais": 6, "ikaanim": 6,
    "pito": 7, "syete": 7, "siyete": 7, "pitong": 7, "ikapito": 7,
    "walo": 8, "otso": 8, "walong": 8, "ikawalo": 8,
    "siyam": 9, "nuwebe": 9, "ikasiyam": 9,
    "sampu": 10, "ikasampu": 10,
    "labing": 10, "labin": 10, "labim": 10,
    "onse": 11, "dose": 12, "trese": 13, "katorse": 14, "kinse": 15,
    "disisais": 16, "disisyete": 17, "disiotso": 18, "disinuwebe": 19,
    "dalawampu": 20, "bente": 20,
    "tatlumpu": 30, "trenta": 30,
    "apatnapu": 40, "kwarenta": 40,
    "limampu": 50, "singkwenta": 50,
    "animnapu": 60, "sesenta": 60,
    "pitumpu": 70, "setenta": 70,
    "walumpu": 80, "otsenta": 80,
    "siyamnapu": 90, "nobenta": 90,
}
_TL_NUMBER_SCALES = {"raan": 100, "daan": 100, "gatos": 100, "libo": 1000}

_NUMBER_WORDS = {**_EN_NUMBER_WORDS, **_TL_NUMBER_WORDS}
_NUMBER_SCALES = {**_EN_NUMBER_SCALES, **_TL_NUMBER_SCALES}
_NUMBER_CONNECTORS = {"na", "ng", "at", "and", "t", "y"}

FILIPINO_DAY_WORDS = {
    "una": "1",
    **WORD_DIGITS,
    "labing-isa": "11", "labing isa": "11", "onse": "11",
    "labindalawa": "12", "dose": "12",
    "labintatlo": "13", "trese": "13",
    "labing-apat": "14", "katorse": "14",
    "labinlima": "15", "kinse": "15",
    "labing-anim": "16", "disisais": "16",
    "labimpito": "17", "disisyete": "17",
    "labingwalo": "18", "disiotso": "18",
    "labinsiyam": "19", "disinuwebe": "19",
    "dalawampu": "20", "bente": "20",
    "tatlumpu": "30", "trenta": "30",
}


def _expand_tagalog_number_contractions(text: str) -> str:
    """Split contracted Tagalog teens fused in a single token.

    e.g. 'labinsiyam' -> 'labin siyam', 'labingwalo' -> 'labing walo'.
    Standalone words ('labing'/'labin'/'labim' = 10) are left untouched so that
    a space-separated phrase like 'labing siyam' is never broken into 'labin g'.
    """
    out: list[str] = []
    for token in text.split():
        low = token.lower()
        if low in _NUMBER_WORDS:
            out.append(token)
            continue
        for prefix in ("labing", "labin", "labim"):
            if low.startswith(prefix) and len(token) > len(prefix):
                out.append(f"{token[: len(prefix)]} {token[len(prefix):]}")
                break
        else:
            out.append(token)
    return " ".join(out)


def _compose_number(words: list[str]) -> Optional[int]:
    """Compose a run of English/Tagalog number words into an integer."""
    total = 0
    current = 0
    seen = False
    for word in words:
        if word in _NUMBER_WORDS:
            current += _NUMBER_WORDS[word]
            seen = True
        elif word in _NUMBER_SCALES:
            scale = _NUMBER_SCALES[word]
            current = (current or 1) * scale
            if scale >= 1000:
                total += current
                current = 0
            seen = True
    if not seen:
        return None
    return total + current


def _date_entities(tokens: list[str]) -> list[tuple[str, int]]:
    """Turn date tokens into ordered ('month'|'num', value) entities."""
    entities: list[tuple[str, int]] = []
    i = 0
    total = len(tokens)
    while i < total:
        tok = tokens[i]
        if tok in MONTH_MAP:
            entities.append(("month", MONTH_MAP[tok]))
            i += 1
            continue
        if re.fullmatch(r"\d{1,4}", tok):
            entities.append(("num", int(tok)))
            i += 1
            continue
        if tok in _NUMBER_WORDS or tok in _NUMBER_SCALES or tok in _NUMBER_CONNECTORS:
            j = i
            parts: list[str] = []
            while j < total and (
                tokens[j] in _NUMBER_WORDS or tokens[j] in _NUMBER_SCALES or tokens[j] in _NUMBER_CONNECTORS
            ):
                parts.append(tokens[j])
                j += 1
            value = _compose_number(parts)
            if value is not None:
                entities.append(("num", value))
            i = j
            continue
        i += 1
    return entities


def _safe_date(year: int, month: int, day: int) -> Optional[date]:
    try:
        return date(int(year), int(month), int(day))
    except (ValueError, TypeError):
        return None


def _interpret_date_entities(entities: list[tuple[str, int]]) -> Optional[date]:
    kinds = [k for k, _ in entities]
    vals = [v for _, v in entities]

    if kinds == ["num", "num", "num"]:
        a, b, c = vals
        if a >= 1000:
            return _safe_date(a, b, c)
        if c >= 1000:
            month, day = a, b
            if month > 12 and day <= 12:
                month, day = day, month
            return _safe_date(c, month, day)
        return None

    if kinds == ["month", "num", "num"]:
        month, day, year = vals[0], vals[1], vals[2]
        return _safe_date(year, month, day)

    if kinds == ["num", "month", "num"]:
        day, month, year = vals[0], vals[1], vals[2]
        return _safe_date(year, month, day)

    return None


def parse_flexible_date(text: str) -> Optional[date]:
    """Parse ISO, slash/dash numeric, or Filipino/English spoken month dates.

    Handles spoken month names and spoken day/year numbers in both English and
    Tagalog (e.g. "Nobyembre dos, dalawang libo at dalawampu't isa" -> 2021-11-02).
    """
    s = _strip_polite_fillers(text)
    s = s.replace("\u2019", "'")
    s = re.sub(r"(\d+)(?:st|nd|rd|th)\b", r"\1", s, flags=re.IGNORECASE)

    num_s = re.sub(r"\s+", " ", re.sub(r"[,]", " ", s)).strip()
    m = re.fullmatch(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})", num_s)
    if m:
        return _safe_date(int(m.group(1)), int(m.group(2)), int(m.group(3)))

    m = re.fullmatch(r"(\d{1,2})[-/](\d{1,2})[-/](\d{4})", num_s)
    if m:
        first, second, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
        month, day = (second, first) if first > 12 else (first, second)
        return _safe_date(year, month, day)

    word_s = re.sub(r"[,]", " , ", s)
    word_s = re.sub(r"\bika[-\s]+", "", word_s, flags=re.IGNORECASE)
    word_s = _expand_tagalog_number_contractions(word_s).lower()
    tokens = [t for t in re.split(r"[\s\-']+", word_s) if t]
    return _interpret_date_entities(_date_entities(tokens))


def _normalize_number(text: str) -> Optional[str]:
    cleaned = _strip_polite_fillers(text).lower()
    digits_only = re.findall(r"\d+", cleaned)
    if digits_only:
        return digits_only[0]
    for token in cleaned.split():
        if token in WORD_DIGITS:
            return WORD_DIGITS[token]
    return None


def _normalize_phone(text: str) -> str:
    cleaned = _strip_polite_fillers(text).lower()
    tokens = re.split(r"[\s\-]+", cleaned)
    converted = []
    for tok in tokens:
        if tok in WORD_DIGITS:
            converted.append(WORD_DIGITS[tok])
        else:
            converted.append(tok)
    joined = "".join(converted)
    if joined.startswith("+"):
        return "+" + re.sub(r"\D", "", joined[1:])
    digits = re.sub(r"\D", "", joined)
    return digits if digits else _strip_polite_fillers(text)


_SKIP_PHRASES = {
    "skip", "skip this", "skip po", "laktawan", "laktaw", "laktawan po",
    "none", "none po", "wala", "wala po", "wala pong", "walang",
    "walang telepono", "walang telephone", "walang numero",
    "wala akong telepono", "wala akong numero", "n/a",
}
_SKIP_PREFIX = re.compile(r"^(?:skip|laktawan|laktaw|none|wala|walang)\b", re.IGNORECASE)


def is_skip_phrase(text: Optional[str]) -> bool:
    """True when a value means "no phone number, skip this question".

    Guarantees skip words (e.g. ``wala``, ``laktawan``) are never converted to
    digits or run through phone validation for the optional telephone question.
    """
    if not text:
        return False
    cleaned = re.sub(r"[^\w\s/]+", " ", str(text).lower())
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned:
        return False
    return cleaned in _SKIP_PHRASES or bool(_SKIP_PREFIX.match(cleaned))


_CHOICE_STOPWORDS = {
    "para", "sa", "ang", "yung", "yun", "ung", "ako", "akin", "ko", "po", "opo",
    "ho", "ay", "ng", "na", "at", "is", "the", "a", "an", "my", "i", "am", "to",
    "for", "of", "and", "or", "o",
}


def _normalize_choice_text(text: str) -> str:
    cleaned = _strip_polite_fillers(text).lower()
    cleaned = re.sub(r"[^a-z0-9/ ]+", " ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _choice_match_keys(choice: dict[str, Any]) -> set[str]:
    """Build English/Tagalog match keys for a select option (value + labels)."""
    keys: set[str] = set()
    for raw in (choice.get("value", ""), choice.get("label_fil", ""), choice.get("label_en", "")):
        norm = re.sub(r"[^a-z0-9/ ]+", " ", str(raw).lower())
        norm = re.sub(r"\s+", " ", norm).strip()
        if not norm:
            continue
        keys.add(norm)
        keys.update(part.strip() for part in norm.split("/") if part.strip())
        keys.update(w for w in norm.split() if len(w) >= 3 and w not in _CHOICE_STOPWORDS)
    return keys


def match_choice(text: str, choices: list[dict[str, Any]]) -> Optional[str]:
    """Match a spoken/typed answer to a select option, accepting English or Tagalog.

    Accepts the option value, its Filipino label, its English label, or any
    meaningful keyword within them (e.g. "asawa", "spouse", "asawa ko",
    "para sa sss", "authorized representative").
    """
    cleaned = _normalize_choice_text(text)
    if not cleaned or not choices:
        return None
    best_value: Optional[str] = None
    best_score = 0
    for choice in choices:
        score = 0
        for key in _choice_match_keys(choice):
            if cleaned == key:
                score = max(score, 1000 + len(key))
            elif re.search(rf"(?<![a-z0-9]){re.escape(key)}(?![a-z0-9])", cleaned):
                score = max(score, 100 + len(key))
        if score > best_score:
            best_score = score
            best_value = str(choice.get("value", ""))
    return best_value if best_score > 0 else None


def _match_choice(text: str, choices: list[dict[str, Any]]) -> Optional[str]:
    return match_choice(text, choices)


def normalize_spoken_answer(
    raw_text: str,
    field_type: str,
    validation_rules: Optional[dict[str, Any]] = None,
    requires_confirmation: bool = True,
) -> NormalizationResult:
    """Normalize a spoken or typed answer without fabricating information."""
    rules = validation_rules or {}
    stripped = _strip_polite_fillers(raw_text)

    if not stripped:
        return NormalizationResult(
            raw_text=raw_text,
            normalized_text="",
            confidence="low",
            needs_confirmation=True,
            note_fil="Walang malinaw na sagot na nakuha. Pakitingnan o i-type ang inyong sagot.",
            note_en="No clear answer detected. Please review or type your answer.",
        )

    if field_type == "date":
        parsed = parse_flexible_date(stripped)
        if parsed:
            iso = parsed.isoformat()
            return NormalizationResult(
                raw_text=raw_text,
                normalized_text=iso,
                confidence="high",
                needs_confirmation=True,
                note_fil=f"Nakuhang petsa: {iso}. Pakisuri kung tama.",
                note_en=f"Recognized date: {iso}. Please verify if correct.",
            )
        return NormalizationResult(
            raw_text=raw_text,
            normalized_text=stripped,
            confidence="low",
            needs_confirmation=True,
            note_fil="Hindi tiyak ang format ng petsa. Pakitama o gamitin ang date selector.",
            note_en="Date format is uncertain. Please edit or use the date picker.",
        )

    if field_type == "number":
        num = _normalize_number(stripped)
        if num is not None:
            return NormalizationResult(
                raw_text=raw_text,
                normalized_text=num,
                confidence="high",
                needs_confirmation=requires_confirmation,
                note_fil="Ito po ang aking narinig. Tama po ba?",
                note_en="Here is what I heard. Is this correct?",
            )
        return NormalizationResult(
            raw_text=raw_text,
            normalized_text=stripped,
            confidence="low",
            needs_confirmation=True,
            note_fil="Pakisuri kung tamang numero ang nailagay.",
            note_en="Please verify that a valid number is entered.",
        )

    if field_type == "phone":
        phone = _normalize_phone(stripped)
        return NormalizationResult(
            raw_text=raw_text,
            normalized_text=phone,
            confidence="medium" if len(phone) >= 7 else "low",
            needs_confirmation=True,
            note_fil="Pakisuri po ang numero ng telepono bago magpatuloy.",
            note_en="Please verify the phone number before continuing.",
        )

    if field_type == "select":
        choices = rules.get("choices", [])
        matched = _match_choice(stripped, choices)
        if matched:
            return NormalizationResult(
                raw_text=raw_text,
                normalized_text=matched,
                confidence="high",
                needs_confirmation=requires_confirmation,
                note_fil="Napiling sagot mula sa listahan. Pakikumpirma.",
                note_en="Matched option from list. Please confirm.",
            )
        return NormalizationResult(
            raw_text=raw_text,
            normalized_text=stripped,
            confidence="low",
            needs_confirmation=True,
            note_fil="Pakibigkas o i-type ang isa sa mga katanggap-tanggap na sagot.",
            note_en="Please say or type one of the accepted answers.",
        )

    if field_type == "address":
        formatted = _title_case_preserving_particles(format_ph_address(stripped))
        return NormalizationResult(
            raw_text=raw_text,
            normalized_text=formatted,
            confidence="medium" if len(formatted) >= 5 else "low",
            needs_confirmation=True,
            note_fil="Pakisuri po ang tirahan. Awtomatikong nailagay ang mga kuwit sa pagitan ng kalye, barangay, lungsod/bayan, at lalawigan.",
            note_en="Please verify the address. Commas were added between the street, barangay, city/municipality, and province.",
        )

    if field_type == "text":
        formatted = _title_case_preserving_particles(stripped)
        return NormalizationResult(
            raw_text=raw_text,
            normalized_text=formatted,
            confidence="medium" if len(formatted) >= 3 else "low",
            needs_confirmation=True,
            note_fil="Pakisuri po ang baybay ng pangalan o lugar bago magpatuloy.",
            note_en="Please verify the spelling of the name or place before continuing.",
        )

    return NormalizationResult(
        raw_text=raw_text,
        normalized_text=stripped,
        confidence="medium",
        needs_confirmation=requires_confirmation,
        note_fil="Ito po ang aking narinig. Tama po ba?",
        note_en="Here is what I heard. Is this correct?",
    )


def static_normalization_fallback(
    raw_text: str,
    field_type: str,
    validation_rules: Optional[dict[str, Any]] = None,
    requires_confirmation: bool = True,
) -> NormalizationResult:
    """Deterministic, offline normalization used whenever no live AI engine is active.

    This is the authoritative fallback for the AI analysis path. It resolves
    spoken/typed answers through the deterministic rules in
    :func:`normalize_spoken_answer` without contacting any external service and
    without ever inventing missing information.
    """
    return normalize_spoken_answer(
        raw_text,
        field_type=field_type,
        validation_rules=validation_rules,
        requires_confirmation=requires_confirmation,
    )
