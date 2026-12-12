"""Filipino/Tagalog & English spoken-answer normalizer for senior citizen input.

Strictly deterministic by default: cleans speech-to-text phrasing and converts
spoken dates/numbers into editable confirmation candidates WITHOUT inventing
any missing information.
"""

from dataclasses import dataclass
from datetime import date
import re
from typing import Any, Optional

import httpx

from app.config import Settings


MONTH_MAP = {
    # English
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
    # Filipino / Tagalog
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
    confidence: str  # high | medium | low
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


def parse_flexible_date(text: str) -> Optional[date]:
    """Parse ISO, slash/dash numeric, or Filipino/English spoken month dates."""
    s = _strip_polite_fillers(text)
    s = re.sub(r"\bika[-\s]+", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\bng\b", " ", s, flags=re.IGNORECASE)
    s = re.sub(r"[,]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()

    # Replace Filipino/English day words (longest first) with digits when followed/preceded by month
    for word, digit in sorted(FILIPINO_DAY_WORDS.items(), key=lambda kv: -len(kv[0])):
        s = re.sub(rf"\b{re.escape(word)}\b", digit, s, flags=re.IGNORECASE)

    # 1. YYYY-MM-DD or YYYY/MM/DD
    m = re.fullmatch(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})", s)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None

    # 2. MM/DD/YYYY or MM-DD-YYYY
    m = re.fullmatch(r"(\d{1,2})[-/](\d{1,2})[-/](\d{4})", s)
    if m:
        first, second, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
        # Prefer MM/DD/YYYY (Philippine standard), fallback DD/MM/YYYY only if first > 12
        month, day = (second, first) if first > 12 else (first, second)
        try:
            return date(year, month, day)
        except ValueError:
            return None

    # 3. Month DD YYYY (e.g., Mayo 14 1958, January 5 1960)
    m = re.fullmatch(r"([A-Za-z]+)\s+(\d{1,2})(?:st|nd|rd|th)?\s+(\d{4})", s, flags=re.IGNORECASE)
    if m:
        mon = MONTH_MAP.get(m.group(1).lower())
        if mon:
            try:
                return date(int(m.group(3)), mon, int(m.group(2)))
            except ValueError:
                return None

    # 4. DD Month YYYY (e.g., 14 Mayo 1958, 5 Enero 1960)
    m = re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]+)\s+(\d{4})", s, flags=re.IGNORECASE)
    if m:
        mon = MONTH_MAP.get(m.group(2).lower())
        if mon:
            try:
                return date(int(m.group(3)), mon, int(m.group(1)))
            except ValueError:
                return None

    return None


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
    # Keep leading + if present, otherwise digits only
    if joined.startswith("+"):
        return "+" + re.sub(r"\D", "", joined[1:])
    digits = re.sub(r"\D", "", joined)
    return digits if digits else _strip_polite_fillers(text)


def _match_choice(text: str, choices: list[dict[str, Any]]) -> Optional[str]:
    cleaned = _strip_polite_fillers(text).lower()
    for ch in choices:
        val = str(ch.get("value", ""))
        l_fil = str(ch.get("label_fil", "")).lower()
        l_en = str(ch.get("label_en", "")).lower()
        if cleaned == val.lower() or cleaned == l_fil or cleaned == l_en:
            return val
        if cleaned and (cleaned in val.lower() or cleaned in l_fil or cleaned in l_en):
            return val
    return None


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
            note_fil="Pakipili ang tamang opsyon sa ibaba.",
            note_en="Please select one of the options below.",
        )

    if field_type in ("text", "address"):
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


async def optional_llm_cleanup(
    raw_text: str,
    field_label: str,
    field_type: str,
    settings: Settings,
) -> Optional[str]:
    """Optional env-configured LLM helper strictly limited to transcript cleanup.

    Never invents missing fields. Returns None unless LLM_PROVIDER and LLM_API_KEY are set.
    """
    if settings.llm_provider.lower() != "openai" or not settings.llm_api_key:
        return None

    prompt = (
        "Clean only speech-to-text filler words or obvious punctuation from the user's spoken "
        f"answer for the field '{field_label}' (type: {field_type}). "
        "Do NOT invent, guess, or add any missing personal information. "
        "If field_type is 'date' and a complete date is spoken, output YYYY-MM-DD; otherwise return "
        "only the cleaned phrase."
    )
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {settings.llm_api_key}"},
                json={
                    "model": settings.llm_model,
                    "temperature": 0,
                    "messages": [
                        {"role": "system", "content": prompt},
                        {"role": "user", "content": raw_text},
                    ],
                },
            )
            resp.raise_for_status()
            data = resp.json()
            return data["choices"][0]["message"]["content"].strip()
    except Exception:
        return None
