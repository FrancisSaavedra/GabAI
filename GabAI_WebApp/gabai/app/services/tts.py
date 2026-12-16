"""Server-side Text-to-Speech using edge-tts natural neural voices.

Keeps the ALL-CAPS -> sentence-case cleanup so full uppercase sentences are not
spelled out, while genuine acronyms (CCRO, PUP, ID, ...) are preserved so they
are read correctly.
"""

import re

import edge_tts

FIL_VOICE = "fil-PH-BlessicaNeural"
EN_VOICE = "en-US-JennyNeural"

KEEP_ACRONYMS = {
    "PUP", "CCRO", "SSS", "GSIS", "PSA", "NSO", "LCR", "ID", "OR", "CRN",
    "PDF", "QR", "SMS", "API", "URL", "ICT", "LGU",
}

SPELL_OUT_ACRONYMS = {"ID", "SSS", "GSIS"}

TAGALOG_MARKERS = {
    "ang", "ng", "mga", "sa", "na", "at", "ay", "po", "opo", "ako", "akin", "aking",
    "ko", "kong", "iyo", "iyong", "ikaw", "ka", "siya", "niya", "ninyo", "inyo",
    "inyong", "namin", "natin", "nila", "kami", "tayo", "si", "ni", "kay", "para",
    "kung", "kapag", "dahil", "ngunit", "pero", "hindi", "wala", "meron", "mayroon",
    "may", "oo", "ito", "iyan", "iyon", "dito", "diyan", "doon", "ano", "sino",
    "saan", "kailan", "paano", "bakit", "ilan", "magkano", "alin", "gusto", "ayaw",
    "kailangan", "maaari", "puwede", "paki", "pakiusap", "salamat", "pasensya",
    "magandang", "umaga", "hapon", "gabi", "araw", "bukas", "kahapon", "ngayon",
    "pangalan", "tirahan", "petsa", "numero", "telepono", "kopya", "layunin",
    "dahilan", "dokumento", "humihiling", "hinihiling", "buong", "kasalukuyang",
    "sarili", "asawa", "anak", "magulang", "kinatawan", "relasyon", "lugar",
    "kapanganakan", "paaralan", "bayan", "lungsod", "probinsya", "barangay",
    "kalye", "bilang", "mahal", "tama", "mali", "ulitin", "suriin",
}

ENGLISH_MARKERS = {
    "the", "is", "are", "was", "what", "your", "you", "my", "name", "full",
    "please", "enter", "number", "how", "many", "when", "where", "why", "who",
    "which", "a", "an", "of", "to", "for", "and", "or", "do", "does", "have",
    "has", "date", "birth", "address", "relationship", "purpose", "contact",
    "phone", "copies", "copy", "self", "spouse", "child", "parent",
    "representative", "senior", "citizen", "benefits", "passport", "travel",
    "legal", "personal", "record", "current", "complete", "given", "middle",
    "last", "first", "month", "day", "year",
}


def detect_language(text: str) -> str | None:
    """Lightweight Tagalog/Filipino vs English detection. Returns 'fil', 'en', or None."""
    if not text:
        return None
    words = re.findall(r"[a-zñ]+", text.lower())
    fil = sum(1 for w in words if w in TAGALOG_MARKERS)
    en = sum(1 for w in words if w in ENGLISH_MARKERS)
    if fil == 0 and en == 0:
        return None
    return "fil" if fil >= 1 and fil >= en else "en"


def _spell_letters(word: str) -> str:
    """Render a letter sequence so the engine spells each letter clearly.

    Each letter is uppercased and followed by a period so neural voices pace
    them out (e.g. "SSS" -> "S. S. S.") instead of slurring them together.
    """
    return " ".join(ch.upper() + "." for ch in word)


def _spell_out_acronyms(token: str, separator: str) -> str:
    """Rewrite one token so selected acronyms are spelled letter-by-letter.

    Slashes become a spoken separator, e.g. "SSS/GSIS," -> "S. S. S. o G. S. I. S.,".
    Any leading/trailing punctuation is preserved.
    """
    m = re.match(r"^([^A-Za-z]*)([A-Za-z/]+)([^A-Za-z]*)$", token)
    if not m:
        return token
    lead, core, trail = m.groups()
    spelled = False
    parts: list[str] = []
    for part in core.split("/"):
        if part.upper() in SPELL_OUT_ACRONYMS and re.search(r"[A-Z]", part):
            spelled = True
            parts.append(_spell_letters(part))
        else:
            parts.append(part)
    if not spelled:
        return token
    return lead + separator.join(parts) + trail


def prepare_text_for_speech(text: str, lang: str | None = None) -> str:
    """Normalize whitespace and de-shout ALL-CAPS words while keeping acronyms.

    Selected acronyms (ID, SSS, GSIS) are also spelled out letter-by-letter for
    the speech engine; the on-screen text is never modified.
    """
    if not text:
        return ""
    s = re.sub(r"\s+", " ", str(text)).strip()
    s = re.sub(r"\s+([,.;:!?])", r"\1", s)
    out = []
    for tok in s.split(" "):
        bare = re.sub(r"[^A-Za-z]", "", tok)
        if len(bare) >= 2 and bare == bare.upper() and bare not in KEEP_ACRONYMS:
            out.append(tok.replace(bare, bare[0] + bare[1:].lower()))
        else:
            out.append(tok)
    s = " ".join(out)
    effective = lang if lang in ("fil", "en") else (detect_language(s) or "fil")
    separator = " or " if effective == "en" else " o "
    s = " ".join(_spell_out_acronyms(tok, separator) for tok in s.split(" "))
    return s


def resolve_voice(text: str, lang: str) -> str:
    """Choose a voice: Tagalog detection wins, otherwise honor the requested lang."""
    detected = detect_language(text)
    target = detected or (lang if lang in ("fil", "en") else "fil")
    return FIL_VOICE if target == "fil" else EN_VOICE


def _edge_rate(scale: float) -> str:
    """Convert a speechSynthesis-style rate scale (0.5-2.0) to an edge-tts percentage."""
    try:
        pct = int(round((float(scale) - 1.0) * 100))
    except (TypeError, ValueError):
        pct = 0
    pct = max(-50, min(100, pct))
    return f"{pct:+d}%"


async def synthesize_speech(text: str, lang: str = "fil", rate: float = 1.0) -> bytes:
    """Generate MP3 audio bytes for the given text via edge-tts."""
    spoken = prepare_text_for_speech(text, lang)
    if not spoken:
        raise ValueError("empty text")
    voice = resolve_voice(spoken, lang)
    communicate = edge_tts.Communicate(spoken, voice, rate=_edge_rate(rate))
    buffer = bytearray()
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            buffer.extend(chunk["data"])
    return bytes(buffer)
