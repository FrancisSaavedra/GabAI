"""Unit tests for Filipino/Tagalog & English spoken answer normalizer."""

from app.services.nlp_normalizer import match_choice, normalize_spoken_answer, parse_flexible_date


def test_parse_filipino_spoken_date():
    assert parse_flexible_date("Mayo 14, 1958 po").isoformat() == "1958-05-14"
    assert parse_flexible_date("ika-lima ng Enero 1960").isoformat() == "1960-01-05"
    assert parse_flexible_date("14 Disyembre 1955").isoformat() == "1955-12-14"


def test_parse_spoken_day_and_year_words():
    assert parse_flexible_date("Nobyembre dos, dalawang libo at dalawampu't isa").isoformat() == "2021-11-02"
    assert parse_flexible_date("ika-2 ng Nobyembre 2021").isoformat() == "2021-11-02"
    assert parse_flexible_date("ikalawa ng Nobyembre 2021").isoformat() == "2021-11-02"
    assert parse_flexible_date("Disyembre 25, dalawang libo at dalawampu").isoformat() == "2020-12-25"
    assert parse_flexible_date("Nobyembre 2, labing siyam na raan limampu't walo").isoformat() == "1958-11-02"
    assert parse_flexible_date("Nobyembre labing siyam na raan limampu't walo") is None


def test_parse_impossible_dates_returns_none():
    assert parse_flexible_date("Pebrero 30, 1960") is None
    assert parse_flexible_date("1960-13-01") is None


def test_bilingual_select_matching_for_relationship():
    choices = [
        {"value": "Sarili (Self)", "label_fil": "Sarili", "label_en": "Self"},
        {"value": "Asawa (Spouse)", "label_fil": "Asawa", "label_en": "Spouse"},
        {"value": "Anak (Child)", "label_fil": "Anak", "label_en": "Child"},
        {"value": "Magulang (Parent)", "label_fil": "Magulang", "label_en": "Parent"},
        {"value": "Kinatawan (Authorized Representative)", "label_fil": "Awtorisadong Kinatawan", "label_en": "Authorized Representative"},
    ]
    assert match_choice("asawa", choices) == "Asawa (Spouse)"
    assert match_choice("spouse", choices) == "Asawa (Spouse)"
    assert match_choice("asawa ko po", choices) == "Asawa (Spouse)"
    assert match_choice("Anak", choices) == "Anak (Child)"
    assert match_choice("child", choices) == "Anak (Child)"
    assert match_choice("magulang", choices) == "Magulang (Parent)"
    assert match_choice("awtorisadong kinatawan", choices) == "Kinatawan (Authorized Representative)"
    assert match_choice("authorized representative", choices) == "Kinatawan (Authorized Representative)"
    assert match_choice("self", choices) == "Sarili (Self)"
    assert match_choice("walang kaugnayan", choices) is None


def test_strip_polite_fillers_for_name():
    res = normalize_spoken_answer("ang pangalan ko ay si juan dela cruz po", "text")
    assert res.normalized_text == "Juan dela Cruz"
    assert res.needs_confirmation is True


def test_spoken_number_normalization():
    res = normalize_spoken_answer("dalawa po", "number")
    assert res.normalized_text == "2"
    assert res.confidence == "high"
