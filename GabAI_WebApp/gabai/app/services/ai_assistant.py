"""Google Gemini AI service for Filipino/English spoken answer extraction & normalization.

SAFETY & CAPSTONE RULES:
- Strictly extracts and formats ONLY what the resident actually said/typed.
- NEVER invents, guesses, or auto-fills missing personal information.
- Always returns a candidate for explicit confirmation by the senior citizen.
- Falls back gracefully to deterministic normalization if GEMINI_API_KEY is unset or unavailable.
"""

from dataclasses import dataclass
import json
from typing import Any, Optional

import httpx

from app.config import Settings
from app.services.nlp_normalizer import format_ph_address, static_normalization_fallback


GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"


@dataclass
class AIExtractionResult:
    raw_text: str
    normalized_text: str
    confidence: str
    needs_confirmation: bool
    needs_clarification: bool
    note_fil: str
    note_en: str
    ai_used: bool
    ai_provider: str


def _build_system_instruction(
    *,
    field_key: str,
    field_label: str,
    field_type: str,
    question_text: str,
    validation_rules: dict[str, Any],
) -> str:
    extra_rules = []
    if field_type == "date":
        extra_rules.append(
            "Convert spoken Filipino/Tagalog/English dates into ISO format YYYY-MM-DD ONLY if day, month, and 4-digit year are explicitly present. If incomplete, keep the raw spoken text and set needs_clarification=true."
        )
    elif field_type == "number":
        extra_rules.append(
            "Convert spoken Filipino/English number words (e.g., 'dalawa', 'tatlo') to digits only. Do not output negative numbers."
        )
    elif field_type == "select":
        choices = [str(c.get("value", "")) for c in (validation_rules.get("choices") or [])]
        if choices:
            extra_rules.append(
                f"Match the user's spoken answer to the closest exact option from: {choices}. If none clearly matches, keep their text and set needs_clarification=true."
            )
    elif validation_rules.get("require_city_province"):
        extra_rules.append(
            "Format place as 'City/Municipality, Province' (e.g., 'Santo Tomas, Batangas'). If either city/municipality or province is missing, do NOT invent the missing part—set needs_clarification=true and politely ask in Filipino/English."
        )
    elif validation_rules.get("require_full_address"):
        extra_rules.append(
            "Format home address as 'Barangay, City/Municipality, Province' (e.g., 'Brgy. Poblacion I, Santo Tomas City, Batangas'). If any part is missing, do NOT invent it—set needs_clarification=true and politely ask."
        )
    elif field_type in ("text", "address"):
        extra_rules.append(
            "Strip polite conversational fillers like 'po', 'opo', 'ang pangalan ko ay', 'ako si', 'si', and format names/places cleanly in proper capitalization."
        )

    return (
        "You are GabAI, a respectful Filipino/English form-completion assistant for senior citizens at the "
        "City Civil Registrar's Office, Santo Tomas City, Batangas.\n"
        f"Current field: '{field_key}' ({field_label}), type: '{field_type}'.\n"
        f"Question asked: \"{question_text}\"\n"
        "STRICT RULES:\n"
        "1. Extract and normalize ONLY information explicitly stated by the user.\n"
        "2. NEVER invent, guess, or complete missing names, dates, barangays, cities, or provinces.\n"
        "3. Use polite, simple Filipino ('po') in clarification_message_fil and simple English in clarification_message_en.\n"
        + "\n".join(f"4.{idx} {r}" for idx, r in enumerate(extra_rules, start=1))
    )


async def _call_gemini(
    *,
    api_key: str,
    model: str,
    system_instruction: str,
    raw_text: str,
    client: Optional[httpx.AsyncClient] = None,
) -> Optional[dict[str, Any]]:
    url = f"{GEMINI_API_BASE}/{model}:generateContent"
    payload = {
        "systemInstruction": {"parts": [{"text": system_instruction}]},
        "contents": [{"role": "user", "parts": [{"text": f"User spoken/typed input: {raw_text}"}]}],
        "generationConfig": {
            "temperature": 0.0,
            "responseMimeType": "application/json",
            "responseSchema": {
                "type": "OBJECT",
                "properties": {
                    "extracted_value": {"type": "STRING"},
                    "confidence": {"type": "STRING", "enum": ["high", "medium", "low"]},
                    "needs_clarification": {"type": "BOOLEAN"},
                    "clarification_message_fil": {"type": "STRING"},
                    "clarification_message_en": {"type": "STRING"},
                },
                "required": [
                    "extracted_value",
                    "confidence",
                    "needs_clarification",
                    "clarification_message_fil",
                    "clarification_message_en",
                ],
            },
        },
    }

    owns_client = client is None
    http = client or httpx.AsyncClient(timeout=10.0)
    try:
        resp = await http.post(
            url,
            headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
            json=payload,
        )
        resp.raise_for_status()
        data = resp.json()
        text = data["candidates"][0]["content"]["parts"][0]["text"]
        return json.loads(text)
    except Exception:
        return None
    finally:
        if owns_client:
            await http.aclose()


async def analyze_spoken_answer_with_ai(
    *,
    raw_text: str,
    field_key: str,
    field_label: str,
    field_type: str,
    question_text: str,
    validation_rules: Optional[dict[str, Any]],
    requires_confirmation: bool,
    settings: Settings,
    http_client: Optional[httpx.AsyncClient] = None,
) -> AIExtractionResult:
    """Normalize and extract a resident's spoken/typed answer using Gemini AI with deterministic fallback."""
    rules = validation_rules or {}
    provider = settings.active_ai_provider
    api_key = settings.active_ai_api_key
    model = settings.active_ai_model

    if provider == "gemini" and api_key and raw_text.strip():
        sys_prompt = _build_system_instruction(
            field_key=field_key,
            field_label=field_label,
            field_type=field_type,
            question_text=question_text,
            validation_rules=rules,
        )
        ai_json = await _call_gemini(
            api_key=api_key,
            model=model,
            system_instruction=sys_prompt,
            raw_text=raw_text,
            client=http_client,
        )
        if ai_json and isinstance(ai_json, dict) and "extracted_value" in ai_json:
            extracted = str(ai_json.get("extracted_value") or "").strip()
            if field_type == "address" and extracted:
                extracted = format_ph_address(extracted)
            confidence = str(ai_json.get("confidence") or "medium").lower()
            if confidence not in ("high", "medium", "low"):
                confidence = "medium"
            needs_clar = bool(ai_json.get("needs_clarification", False))
            msg_fil = str(ai_json.get("clarification_message_fil") or "").strip()
            msg_en = str(ai_json.get("clarification_message_en") or "").strip()

            return AIExtractionResult(
                raw_text=raw_text,
                normalized_text=extracted,
                confidence=confidence,
                needs_confirmation=True,
                needs_clarification=needs_clar,
                note_fil=msg_fil or "Ito po ang naunawaan ng GabAI. Tama po ba?",
                note_en=msg_en or "Here is what GabAI understood. Is this correct?",
                ai_used=True,
                ai_provider="gemini",
            )

    det = static_normalization_fallback(
        raw_text,
        field_type=field_type,
        validation_rules=rules,
        requires_confirmation=requires_confirmation,
    )
    return AIExtractionResult(
        raw_text=raw_text,
        normalized_text=det.normalized_text,
        confidence=det.confidence,
        needs_confirmation=det.needs_confirmation,
        needs_clarification=(det.confidence == "low"),
        note_fil=det.note_fil,
        note_en=det.note_en,
        ai_used=False,
        ai_provider=provider if provider != "none" else "rule_based_fallback",
    )
