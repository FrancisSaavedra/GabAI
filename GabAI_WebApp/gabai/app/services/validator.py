"""Validation engine for GabAI form answers (single-field & cross-field consistency)."""

from dataclasses import dataclass
from datetime import date
import re
from typing import Any, Optional

from app.services.nlp_normalizer import parse_flexible_date


@dataclass
class ValidationIssue:
    field_key: str
    rule_code: str
    severity: str  # error | warning
    message_fil: str
    message_en: str


@dataclass
class FieldValidationResult:
    is_valid: bool
    normalized_value: str
    issues: list[ValidationIssue]


def validate_field_answer(
    *,
    field_key: str,
    field_type: str,
    is_required: bool,
    validation_rules: Optional[dict[str, Any]],
    raw_value: Optional[str],
) -> FieldValidationResult:
    """Validate an individual form field answer according to its type and rules."""
    rules = validation_rules or {}
    val = (raw_value or "").strip()
    issues: list[ValidationIssue] = []

    if not val:
        if is_required:
            issues.append(
                ValidationIssue(
                    field_key=field_key,
                    rule_code="REQUIRED_FIELD",
                    severity="error",
                    message_fil="Pakisuri po ang inyong sagot. May kulang na impormasyon.",
                    message_en="Please check your answer. Required information is missing.",
                )
            )
            return FieldValidationResult(is_valid=False, normalized_value="", issues=issues)
        return FieldValidationResult(is_valid=True, normalized_value="", issues=[])

    normalized = re.sub(r"\s+", " ", val)

    if field_type == "date":
        parsed = parse_flexible_date(normalized)
        if not parsed:
            issues.append(
                ValidationIssue(
                    field_key=field_key,
                    rule_code="INVALID_DATE",
                    severity="error",
                    message_fil="May kailangang itama sa petsa. Gamitin ang format na Taon-Buwan-Araw (hal. 1958-05-14) o buwang nakasulat (hal. Mayo 14, 1958).",
                    message_en="Invalid or impossible date. Please use YYYY-MM-DD (e.g., 1958-05-14) or a valid calendar date.",
                )
            )
            return FieldValidationResult(is_valid=False, normalized_value=normalized, issues=issues)

        min_year = int(rules.get("min_year", 1900))
        if parsed.year < min_year:
            issues.append(
                ValidationIssue(
                    field_key=field_key,
                    rule_code="DATE_TOO_EARLY",
                    severity="error",
                    message_fil=f"May kailangang itama sa petsa. Ang taon ay hindi dapat mas mababa sa {min_year}.",
                    message_en=f"Year must not be earlier than {min_year}.",
                )
            )

        if rules.get("no_future_date", False) and parsed > date.today():
            issues.append(
                ValidationIssue(
                    field_key=field_key,
                    rule_code="FUTURE_DATE_NOT_ALLOWED",
                    severity="error",
                    message_fil="Hindi maaaring sa hinaharap ang petsang ito. Pakisuri po ang tamang taon at petsa.",
                    message_en="This date cannot be in the future. Please check the year and date.",
                )
            )

        normalized = parsed.isoformat()

    elif field_type == "number":
        if not re.fullmatch(r"-?\d+", normalized):
            issues.append(
                ValidationIssue(
                    field_key=field_key,
                    rule_code="INVALID_NUMBER",
                    severity="error",
                    message_fil="May kailangang itama sa inyong sagot. Numero lamang po ang ilagay (hal. 1 o 2).",
                    message_en="Please enter a whole number (e.g., 1 or 2).",
                )
            )
            return FieldValidationResult(is_valid=False, normalized_value=normalized, issues=issues)

        num_val = int(normalized)
        min_v = rules.get("min_value")
        max_v = rules.get("max_value")
        if min_v is not None and num_val < int(min_v):
            issues.append(
                ValidationIssue(
                    field_key=field_key,
                    rule_code="NUMBER_TOO_SMALL",
                    severity="error",
                    message_fil=f"Hindi maaaring negatibo o mas mababa sa {min_v} ang bilang.",
                    message_en=f"Value cannot be negative or less than {min_v}.",
                )
            )
        if max_v is not None and num_val > int(max_v):
            issues.append(
                ValidationIssue(
                    field_key=field_key,
                    rule_code="NUMBER_TOO_LARGE",
                    severity="error",
                    message_fil=f"Ang bilang ay hindi dapat lumampas sa {max_v}.",
                    message_en=f"Value must not exceed {max_v}.",
                )
            )

    elif field_type == "phone":
        digits = re.sub(r"[\s\-()]", "", normalized)
        if not re.fullmatch(r"(?:\+?63|0)\d{9,10}", digits):
            issues.append(
                ValidationIssue(
                    field_key=field_key,
                    rule_code="INVALID_PHONE",
                    severity="error",
                    message_fil="May kailangang itama sa contact number. Halimbawa ng tamang numero: 09171234567.",
                    message_en="Invalid Philippine phone format. Example: 09171234567.",
                )
            )
        else:
            normalized = digits

    elif field_type == "select":
        choices = rules.get("choices", [])
        if choices:
            allowed_values = {str(c.get("value", "")): str(c.get("value", "")) for c in choices}
            matched = None
            low = normalized.lower()
            for c in choices:
                v = str(c.get("value", ""))
                lf = str(c.get("label_fil", "")).lower()
                le = str(c.get("label_en", "")).lower()
                if low == v.lower() or low == lf or low == le:
                    matched = v
                    break
            if not matched:
                issues.append(
                    ValidationIssue(
                        field_key=field_key,
                        rule_code="INVALID_CHOICE",
                        severity="error",
                        message_fil="Pakipili ang isa sa mga nakalistang sagot.",
                        message_en="Please select one of the listed options.",
                    )
                )
            else:
                normalized = allowed_values[matched]

    else:  # text or address
        min_len = int(rules.get("min_length", 1))
        max_len = int(rules.get("max_length", 250))
        if len(normalized) < min_len:
            issues.append(
                ValidationIssue(
                    field_key=field_key,
                    rule_code="TOO_SHORT",
                    severity="error",
                    message_fil=f"Masyadong maikli ang sagot. Pakilagay ang kumpletong impormasyon (hindi bababa sa {min_len} letra).",
                    message_en=f"Answer is too short. Please provide at least {min_len} characters.",
                )
            )
        if len(normalized) > max_len:
            issues.append(
                ValidationIssue(
                    field_key=field_key,
                    rule_code="TOO_LONG",
                    severity="error",
                    message_fil=f"Masyadong mahaba ang sagot (hindi dapat lumampas sa {max_len} letra).",
                    message_en=f"Answer must not exceed {max_len} characters.",
                )
            )
        if rules.get("name_format"):
            if re.fullmatch(r"[\d\W_]+", normalized):
                issues.append(
                    ValidationIssue(
                        field_key=field_key,
                        rule_code="INVALID_NAME",
                        severity="error",
                        message_fil="May kailangang itama sa pangalan. Pakilagay ang tamang pangalan gamit ang mga letra.",
                        message_en="Please enter a valid name using letters.",
                    )
                )
            elif len(normalized.split()) < 2 and normalized.lower() not in {"hindi nakasaad", "not applicable", "n/a"}:
                issues.append(
                    ValidationIssue(
                        field_key=field_key,
                        rule_code="INCOMPLETE_NAME",
                        severity="warning",
                        message_fil="Pakisuri po kung kumpleto ang Pangalan at Apelyido.",
                        message_en="Please check if both First Name and Last Name are included.",
                    )
                )

        pattern = rules.get("pattern")
        if pattern and not re.fullmatch(pattern, normalized):
            issues.append(
                ValidationIssue(
                    field_key=field_key,
                    rule_code="PATTERN_MISMATCH",
                    severity="error",
                    message_fil="May kailangang itama sa format ng inyong sagot.",
                    message_en="Your answer format does not match the required pattern.",
                )
            )

        if rules.get("require_city_province"):
            parts = [p.strip() for p in re.split(r"[,;]+", normalized) if p.strip()]
            valid_parts = [p for p in parts if len(re.sub(r"[^A-Za-z]", "", p)) >= 2]
            if len(valid_parts) < 2:
                issues.append(
                    ValidationIssue(
                        field_key=field_key,
                        rule_code="MISSING_CITY_OR_PROVINCE",
                        severity="error",
                        message_fil="Pakilagay po ang Lungsod/Bayan at Lalawigan na pinaghihiwalay ng kuwit (hal. Santo Tomas, Batangas).",
                        message_en="Please include both City/Municipality and Province separated by a comma (e.g., Santo Tomas, Batangas).",
                    )
                )

        if rules.get("require_full_address"):
            parts = [p.strip() for p in re.split(r"[,;]+", normalized) if p.strip()]
            valid_parts = [p for p in parts if len(re.sub(r"[^A-Za-z0-9]", "", p)) >= 2]
            if len(valid_parts) < 3:
                issues.append(
                    ValidationIssue(
                        field_key=field_key,
                        rule_code="INCOMPLETE_HOME_ADDRESS",
                        severity="error",
                        message_fil="Pakilagay po ang kumpletong tirahan: Barangay, Lungsod/Bayan, at Lalawigan na pinaghihiwalay ng kuwit (hal. Brgy. Poblacion I, Santo Tomas City, Batangas).",
                        message_en="Please include Barangay, City/Municipality, and Province separated by commas (e.g., Brgy. Poblacion I, Santo Tomas City, Batangas).",
                    )
                )

    has_error = any(i.severity == "error" for i in issues)
    return FieldValidationResult(is_valid=not has_error, normalized_value=normalized, issues=issues)


def validate_cross_field_consistency(answers_by_key: dict[str, str]) -> list[ValidationIssue]:
    """Detect logical inconsistencies across related answers in a request session."""
    issues: list[ValidationIssue] = []

    rel = (answers_by_key.get("relationship_to_owner") or "").lower()
    req_name = (answers_by_key.get("requester_full_name") or "").strip().lower()
    owner_name = (answers_by_key.get("document_owner_name") or "").strip().lower()

    if "sarili" in rel or "self" in rel:
        if req_name and owner_name and req_name != owner_name:
            issues.append(
                ValidationIssue(
                    field_key="document_owner_name",
                    rule_code="SELF_NAME_MISMATCH",
                    severity="warning",
                    message_fil="Napili ninyo ang 'Sarili' bilang relasyon ngunit magkaiba ang Pangalan ng Humihiling at Pangalan sa Dokumento. Pakisuri po kung tama.",
                    message_en="You selected 'Self' as relationship, but Requester Name and Document Owner Name differ. Please verify.",
                )
            )
        deceased_name = (answers_by_key.get("deceased_full_name") or "").strip().lower()
        if deceased_name:
            issues.append(
                ValidationIssue(
                    field_key="relationship_to_owner",
                    rule_code="DECEASED_SELF_CONFLICT",
                    severity="error",
                    message_fil="Hindi maaaring 'Sarili' ang relasyon para sa Sertipiko ng Kamatayan. Pakipili ang tamang relasyon sa yumao.",
                    message_en="Relationship cannot be 'Self' for a Certificate of Death. Please select your relationship to the deceased.",
                )
            )

    birth_str = answers_by_key.get("birth_date")
    death_str = answers_by_key.get("death_date")
    marriage_str = answers_by_key.get("marriage_date")

    b_date = parse_flexible_date(birth_str) if birth_str else None
    d_date = parse_flexible_date(death_str) if death_str else None
    m_date = parse_flexible_date(marriage_str) if marriage_str else None

    if b_date and d_date and d_date < b_date:
        issues.append(
            ValidationIssue(
                field_key="death_date",
                rule_code="DEATH_BEFORE_BIRTH",
                severity="error",
                message_fil="Ang petsa ng pagkamatay ay hindi maaaring mas maaga kaysa sa petsa ng kapanganakan.",
                message_en="Date of death cannot be earlier than date of birth.",
            )
        )

    if b_date and m_date and m_date < b_date:
        issues.append(
            ValidationIssue(
                field_key="marriage_date",
                rule_code="MARRIAGE_BEFORE_BIRTH",
                severity="error",
                message_fil="Ang petsa ng kasal ay hindi maaaring mas maaga kaysa sa petsa ng kapanganakan.",
                message_en="Date of marriage cannot be earlier than date of birth.",
            )
        )

    return issues
