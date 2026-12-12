"""Unit tests for GabAI form validation engine."""

from app.services.validator import validate_cross_field_consistency, validate_field_answer


def test_required_empty_field_returns_filipino_error():
    res = validate_field_answer(
        field_key="requester_full_name",
        field_type="text",
        is_required=True,
        validation_rules={"min_length": 3},
        raw_value="   ",
    )
    assert not res.is_valid
    assert res.issues[0].rule_code == "REQUIRED_FIELD"
    assert "May kulang na impormasyon" in res.issues[0].message_fil


def test_future_date_rejected_when_disallowed():
    res = validate_field_answer(
        field_key="birth_date",
        field_type="date",
        is_required=True,
        validation_rules={"no_future_date": True, "min_year": 1900},
        raw_value="2099-01-01",
    )
    assert not res.is_valid
    assert any(i.rule_code == "FUTURE_DATE_NOT_ALLOWED" for i in res.issues)


def test_impossible_date_rejected():
    res = validate_field_answer(
        field_key="birth_date",
        field_type="date",
        is_required=True,
        validation_rules={"no_future_date": True},
        raw_value="1960-02-30",
    )
    assert not res.is_valid
    assert any(i.rule_code == "INVALID_DATE" for i in res.issues)


def test_phone_validation_optional_and_valid():
    empty_opt = validate_field_answer(
        field_key="contact_number",
        field_type="phone",
        is_required=False,
        validation_rules={"phone_ph": True},
        raw_value="",
    )
    assert empty_opt.is_valid

    valid_ph = validate_field_answer(
        field_key="contact_number",
        field_type="phone",
        is_required=False,
        validation_rules={"phone_ph": True},
        raw_value="0917 123 4567",
    )
    assert valid_ph.is_valid
    assert valid_ph.normalized_value == "09171234567"


def test_cross_field_self_name_warning_and_death_self_error():
    issues = validate_cross_field_consistency(
        {
            "relationship_to_owner": "Sarili (Self)",
            "requester_full_name": "Maria Reyes",
            "document_owner_name": "Pedro Santos",
        }
    )
    assert any(i.rule_code == "SELF_NAME_MISMATCH" for i in issues)

    death_issues = validate_cross_field_consistency(
        {
            "relationship_to_owner": "Sarili (Self)",
            "deceased_full_name": "Pedro Santos",
        }
    )
    assert any(i.rule_code == "DECEASED_SELF_CONFLICT" and i.severity == "error" for i in death_issues)


def test_negative_copies_and_place_address_validation():
    neg = validate_field_answer(
        field_key="copies_requested",
        field_type="number",
        is_required=True,
        validation_rules={"min_value": 1, "max_value": 10},
        raw_value="-2",
    )
    assert not neg.is_valid
    assert any(i.rule_code == "NUMBER_TOO_SMALL" for i in neg.issues)

    bad_birth_place = validate_field_answer(
        field_key="birth_place",
        field_type="address",
        is_required=True,
        validation_rules={"min_length": 3, "require_city_province": True},
        raw_value="Santo Tomas",
    )
    assert not bad_birth_place.is_valid
    assert any(i.rule_code == "MISSING_CITY_OR_PROVINCE" for i in bad_birth_place.issues)

    ok_birth_place = validate_field_answer(
        field_key="birth_place",
        field_type="address",
        is_required=True,
        validation_rules={"min_length": 3, "require_city_province": True},
        raw_value="Santo Tomas, Batangas",
    )
    assert ok_birth_place.is_valid

    bad_home_addr = validate_field_answer(
        field_key="requester_address",
        field_type="address",
        is_required=True,
        validation_rules={"min_length": 5, "require_full_address": True},
        raw_value="Santo Tomas, Batangas",
    )
    assert not bad_home_addr.is_valid
    assert any(i.rule_code == "INCOMPLETE_HOME_ADDRESS" for i in bad_home_addr.issues)

    ok_home_addr = validate_field_answer(
        field_key="requester_address",
        field_type="address",
        is_required=True,
        validation_rules={"min_length": 5, "require_full_address": True},
        raw_value="Brgy. Poblacion I, Santo Tomas City, Batangas",
    )
    assert ok_home_addr.is_valid
