"""Unit tests for Google Gemini AI answer extraction and fallback behavior."""

import asyncio
import json

import httpx

from app.config import Settings
from app.services.ai_assistant import analyze_spoken_answer_with_ai


def test_gemini_extraction_parses_structured_response():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["api_key_header"] = request.headers.get("x-goog-api-key")
        body = {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {
                                "text": json.dumps(
                                    {
                                        "extracted_value": "1958-05-14",
                                        "confidence": "high",
                                        "needs_clarification": False,
                                        "clarification_message_fil": "Ito po ang petsang narinig: 1958-05-14. Tama po ba?",
                                        "clarification_message_en": "Date recognized: 1958-05-14. Is this correct?",
                                    }
                                )
                            }
                        ]
                    }
                }
            ]
        }
        return httpx.Response(200, json=body)

    settings = Settings(gemini_api_key="test-gemini-key", gemini_model="gemini-2.5-flash")
    transport = httpx.MockTransport(handler)

    async def run():
        async with httpx.AsyncClient(transport=transport) as client:
            return await analyze_spoken_answer_with_ai(
                raw_text="ipinanganak po noong Mayo labing-apat labing siyam na raan limampu't walo",
                field_key="birth_date",
                field_label="Petsa ng Kapanganakan",
                field_type="date",
                question_text="KAILAN PO ANG PETSA NG KAPANGANAKAN?",
                validation_rules={"no_future_date": True},
                requires_confirmation=True,
                settings=settings,
                http_client=client,
            )

    res = asyncio.run(run())
    assert captured["api_key_header"] == "test-gemini-key"
    assert "gemini-2.5-flash:generateContent" in captured["url"]
    assert res.ai_used is True
    assert res.ai_provider == "gemini"
    assert res.normalized_text == "1958-05-14"
    assert res.needs_confirmation is True
    assert res.needs_clarification is False


def test_gemini_failure_falls_back_gracefully():
    def failing_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"error": "unavailable"})

    settings = Settings(gemini_api_key="test-gemini-key", gemini_model="gemini-2.5-flash")
    transport = httpx.MockTransport(failing_handler)

    async def run():
        async with httpx.AsyncClient(transport=transport) as client:
            return await analyze_spoken_answer_with_ai(
                raw_text="Mayo 14, 1958 po",
                field_key="birth_date",
                field_label="Petsa ng Kapanganakan",
                field_type="date",
                question_text="KAILAN PO ANG PETSA NG KAPANGANAKAN?",
                validation_rules={"no_future_date": True},
                requires_confirmation=True,
                settings=settings,
                http_client=client,
            )

    res = asyncio.run(run())
    assert res.ai_used is False
    assert res.normalized_text == "1958-05-14"
    assert res.needs_confirmation is True


def test_no_live_ai_uses_static_deterministic_fallback():
    settings = Settings(gemini_api_key="", llm_provider="gemini", llm_api_key="")

    async def run():
        return await analyze_spoken_answer_with_ai(
            raw_text="Nobyembre 2, labing siyam na raan limampu't walo",
            field_key="death_date",
            field_label="Petsa ng Kamatayan",
            field_type="date",
            question_text="KAILAN PO ANG PETSA NG KAMATAYAN?",
            validation_rules={"no_future_date": True},
            requires_confirmation=True,
            settings=settings,
        )

    res = asyncio.run(run())
    assert settings.active_ai_provider == "none"
    assert res.ai_used is False
    assert res.ai_provider == "rule_based_fallback"
    assert res.normalized_text == "1958-11-02"
    assert res.needs_confirmation is True

