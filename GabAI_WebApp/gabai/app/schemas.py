"""Pydantic v2 request and response schemas for GabAI."""

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field, field_validator


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=2, max_length=64)
    password: str = Field(..., min_length=4, max_length=128)


class UserSummary(BaseModel):
    id: int
    username: str
    full_name: str
    email: Optional[str] = None
    role: str
    is_active: bool
    last_login_at: Optional[datetime] = None


class CreateSessionRequest(BaseModel):
    document_type_code: str
    language: str = Field(default="fil", pattern="^(fil|en)$")
    input_mode: str = Field(default="voice", pattern="^(voice|text)$")


class UpdateSessionModeRequest(BaseModel):
    language: Optional[str] = Field(default=None, pattern="^(fil|en)$")
    input_mode: Optional[str] = Field(default=None, pattern="^(voice|text)$")


class SubmitAnswerRequest(BaseModel):
    field_id: int
    answer_value: str = Field(default="", max_length=1000)
    raw_transcript: Optional[str] = Field(default=None, max_length=1000)
    input_mode: str = Field(default="text", pattern="^(voice|text)$")
    is_confirmed: bool = True


class NormalizeAnswerRequest(BaseModel):
    field_id: int
    raw_text: str = Field(default="", max_length=1000)


class ResidentFeedbackRequest(BaseModel):
    rating: int = Field(..., ge=1, le=5)
    ease_label: Optional[str] = Field(default=None, max_length=40)
    comment: Optional[str] = Field(default=None, max_length=600)


class GeneratePdfRequest(BaseModel):
    confirmed_by_resident: bool = True


class StaffReviewUpdateRequest(BaseModel):
    review_status: str = Field(..., pattern="^(pending_review|reviewed|needs_correction)$")
    staff_notes: Optional[str] = Field(default=None, max_length=1500)
    rating: Optional[int] = Field(default=None, ge=1, le=5)


class CreateStaffUserRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=64, pattern="^[a-zA-Z0-9_.-]+$")
    full_name: str = Field(..., min_length=2, max_length=150)
    email: Optional[str] = Field(default=None, max_length=150)
    password: str = Field(..., min_length=8, max_length=128)
    role_name: str = Field(..., pattern="^(staff|admin)$")


class UpdateStaffUserRequest(BaseModel):
    full_name: Optional[str] = Field(default=None, min_length=2, max_length=150)
    email: Optional[str] = Field(default=None, max_length=150)
    role_name: Optional[str] = Field(default=None, pattern="^(staff|admin)$")
    is_active: Optional[bool] = None
    new_password: Optional[str] = Field(default=None, min_length=8, max_length=128)


class RequirementPayload(BaseModel):
    document_type_id: int
    title_fil: str = Field(..., min_length=2, max_length=200)
    title_en: str = Field(..., min_length=2, max_length=200)
    details_fil: str = Field(..., min_length=2, max_length=2000)
    details_en: str = Field(..., min_length=2, max_length=2000)
    is_placeholder: bool = False
    sort_order: int = Field(default=1, ge=1, le=100)
    is_active: bool = True


class TemplatePayload(BaseModel):
    document_type_id: int
    name: str = Field(..., min_length=3, max_length=200)
    version: str = Field(default="1.0", min_length=1, max_length=32)
    paper_size: str = Field(default="LETTER", pattern="^(LETTER|LEGAL|A4)$")
    is_sample_template: bool = True
    is_active: bool = True


class FormFieldPayload(BaseModel):
    field_key: str = Field(..., min_length=2, max_length=80, pattern="^[a-zA-Z0-9_]+$")
    label_fil: str = Field(..., min_length=2, max_length=200)
    label_en: str = Field(..., min_length=2, max_length=200)
    question_fil: str = Field(..., min_length=3, max_length=1000)
    question_en: str = Field(..., min_length=3, max_length=1000)
    hint_fil: str = Field(default="", max_length=500)
    hint_en: str = Field(default="", max_length=500)
    field_type: str = Field(..., pattern="^(text|date|select|number|phone|address)$")
    is_required: bool = True
    requires_confirmation: bool = True
    validation_rules: dict[str, Any] = Field(default_factory=dict)
    pdf_layout: dict[str, Any] = Field(default_factory=dict)
    sort_order: int = Field(default=1, ge=1, le=200)
    is_active: bool = True

    @field_validator("field_key")
    @classmethod
    def lowercase_key(cls, v: str) -> str:
        return v.strip().lower()


class SystemLabelUpdateRequest(BaseModel):
    text_fil: str = Field(..., min_length=1, max_length=1000)
    text_en: str = Field(..., min_length=1, max_length=1000)


class DbRoleCreateRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=63, pattern="^[a-zA-Z_][a-zA-Z0-9_]*$")
    can_login: bool = True
    password: Optional[str] = Field(default=None, max_length=128)
    can_create_db: bool = False
    can_create_role: bool = False


class DbPrivilegeRequest(BaseModel):
    role: str = Field(..., min_length=1, max_length=63, pattern="^[a-zA-Z_][a-zA-Z0-9_]*$")
    kind: str = Field(..., pattern="^(SCHEMA|ALL_TABLES|TABLE|ALL_SEQUENCES|SEQUENCE)$")
    schema_name: str = Field(..., pattern="^(gabai|gabai_app)$")
    object_name: Optional[str] = Field(
        default=None, max_length=63, pattern="^[a-zA-Z_][a-zA-Z0-9_]*$"
    )
    privileges: list[str] = Field(..., min_length=1)
