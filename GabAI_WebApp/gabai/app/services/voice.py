"""Ephemeral in-memory speech-to-text helper.

PRIVACY RULE: Audio bytes are NEVER saved to disk or database. They are processed
strictly in memory and discarded immediately after returning the transcript.
"""

from typing import Optional

import httpx

from app.config import Settings


async def transcribe_audio_ephemeral(
    audio_bytes: bytes,
    filename: str,
    content_type: str,
    language: str,
    settings: Settings,
) -> dict:
    """Transcribe uploaded audio bytes in memory via env-configured STT provider."""
    provider = settings.stt_provider.lower().strip()

    if provider in ("", "none") or not settings.stt_api_key:
        return {
            "supported": False,
            "provider": "browser_web_speech",
            "transcript": "",
            "message_fil": "Ang mikropono ay gumagamit ng built-in browser speech recognition. Kung hindi gumana sa browser na ito, maaari pong i-type ang sagot.",
            "message_en": "Server STT API is not configured; using browser Web Speech API or text input.",
        }

    lang_code = "tl" if language == "fil" else "en"
    endpoint = (
        "https://api.groq.com/openai/v1/audio/transcriptions"
        if provider == "groq"
        else "https://api.openai.com/v1/audio/transcriptions"
    )

    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(
                endpoint,
                headers={"Authorization": f"Bearer {settings.stt_api_key}"},
                files={"file": (filename or "speech.webm", audio_bytes, content_type or "audio/webm")},
                data={"model": settings.stt_model, "language": lang_code},
            )
            resp.raise_for_status()
            payload = resp.json()
            text = (payload.get("text") or "").strip()
            return {
                "supported": True,
                "provider": provider,
                "transcript": text,
                "message_fil": "Ito po ang aking narinig. Tama po ba?" if text else "Pasensya na po, hindi ko naintindihan. Maaari po ba ninyong ulitin?",
                "message_en": "Here is what I heard. Is this correct?" if text else "Sorry, I did not understand. Could you please repeat?",
            }
    except Exception:
        return {
            "supported": False,
            "provider": provider,
            "transcript": "",
            "message_fil": "Pasensya na po, nagkaroon ng aberya sa pagdinig. Maaari po ninyong subukan muli o i-type ang sagot.",
            "message_en": "Speech service encountered an error. Please retry or type your answer.",
        }
