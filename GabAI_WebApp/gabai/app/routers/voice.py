"""Voice interaction endpoints (ephemeral in-memory STT only)."""

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status

from app.config import Settings, get_settings
from app.services.voice import transcribe_audio_ephemeral

router = APIRouter(prefix="/api/voice", tags=["voice"])

MAX_AUDIO_BYTES = 5 * 1024 * 1024


@router.get("/status")
def voice_status(settings: Settings = Depends(get_settings)):
    provider = settings.stt_provider.lower().strip()
    server_stt_ready = provider not in ("", "none") and bool(settings.stt_api_key)
    ai_provider = settings.active_ai_provider
    return {
        "browser_web_speech_supported": True,
        "server_stt_configured": server_stt_ready,
        "server_stt_provider": provider if server_stt_ready else "none",
        "ai_provider": ai_provider,
        "ai_configured": ai_provider != "none",
        "ai_model": settings.active_ai_model if ai_provider != "none" else "rule_based_fallback",
        "default_speech_lang": "fil-PH",
    }


@router.post("/transcribe")
async def transcribe_audio(
    audio: UploadFile = File(...),
    language: str = Form(default="fil"),
    context: str = Form(default=""),
    settings: Settings = Depends(get_settings),
):
    """Accept audio strictly in memory and discard immediately after transcription."""
    audio_bytes = await audio.read(MAX_AUDIO_BYTES + 1)
    if len(audio_bytes) > MAX_AUDIO_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Masyadong malaki ang audio clip. Subukan po ang mas maikling sagot.",
        )
    if not audio_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Walang audio na natanggap.",
        )

    result = await transcribe_audio_ephemeral(
        audio_bytes=audio_bytes,
        filename=audio.filename or "speech.webm",
        content_type=audio.content_type or "audio/webm",
        language=language,
        settings=settings,
        context=context,
    )
    del audio_bytes
    return result
