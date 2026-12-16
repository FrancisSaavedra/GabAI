"""Server-side Text-to-Speech endpoint (edge-tts neural voices)."""

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.services.tts import synthesize_speech

router = APIRouter(prefix="/api", tags=["tts"])


class TtsRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=2000)
    lang: str = Field(default="fil")
    rate: float = Field(default=1.0)


@router.post("/tts")
async def synthesize(payload: TtsRequest):
    """Return MP3 audio generated from the given text via edge-tts."""
    try:
        audio = await synthesize_speech(payload.text, payload.lang, payload.rate)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Walang text na ipapadala / No text provided.",
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"TTS provider error: {exc}",
        )
    if not audio:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="TTS provider returned no audio.",
        )
    return Response(
        content=audio,
        media_type="audio/mpeg",
        headers={"Cache-Control": "no-store"},
    )
