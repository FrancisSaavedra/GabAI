"""Unit tests for Filipino/Tagalog & English spoken answer normalizer."""

from app.services.nlp_normalizer import normalize_spoken_answer, parse_flexible_date


def test_parse_filipino_spoken_date():
    assert parse_flexible_date("Mayo 14, 1958 po").isoformat() == "1958-05-14"
    assert parse_flexible_date("ika-lima ng Enero 1960").isoformat() == "1960-01-05"
    assert parse_flexible_date("14 Disyembre 1955").isoformat() == "1955-12-14"


def test_parse_impossible_dates_returns_none():
    assert parse_flexible_date("Pebrero 30, 1960") is None
    assert parse_flexible_date("1960-13-01") is None


def test_strip_polite_fillers_for_name():
    res = normalize_spoken_answer("ang pangalan ko ay si juan dela cruz po", "text")
    assert res.normalized_text == "Juan dela Cruz"
    assert res.needs_confirmation is True


def test_spoken_number_normalization():
    res = normalize_spoken_answer("dalawa po", "number")
    assert res.normalized_text == "2"
    assert res.confidence == "high"
