"""Public Resident / Senior Citizen kiosk API endpoints."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import secrets

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.config import Settings, get_settings
from app.db import get_db
from app.models import (
    ConversationTurn,
    DocumentRequirement,
    DocumentType,
    Feedback,
    FormAnswer,
    FormField,
    FormTemplate,
    GeneratedDocument,
    RequestSession,
    SystemLabel,
    ValidationFlag,
)
from app.schemas import (
    CreateSessionRequest,
    GeneratePdfRequest,
    NormalizeAnswerRequest,
    ResidentFeedbackRequest,
    SubmitAnswerRequest,
    UpdateSessionModeRequest,
)
from app.services.ai_assistant import analyze_spoken_answer_with_ai
from app.services.audit import log_audit
from app.services.cleanup import purge_session_personal_data
from app.services.dialogue import get_answers_map, get_ordered_active_fields
from app.services.pdf_generator import generate_request_pdf
from app.services.validator import validate_cross_field_consistency, validate_field_answer

router = APIRouter(prefix="/api/resident", tags=["resident"])


def _generate_reference_code() -> str:
    year = datetime.now(timezone.utc).year
    suffix = secrets.token_hex(3).upper()
    return f"GAB-{year}-{suffix}"


def _load_session_or_404(db: Session, reference_code: str) -> RequestSession:
    stmt = (
        select(RequestSession)
        .options(
            joinedload(RequestSession.template).joinedload(FormTemplate.fields),
            joinedload(RequestSession.template).joinedload(FormTemplate.document_type),
            joinedload(RequestSession.answers),
            joinedload(RequestSession.generated_document),
        )
        .where(RequestSession.reference_code == reference_code.strip())
    )
    session = db.execute(stmt).unique().scalar_one_or_none()
    if not session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Hindi mahanap ang request session.",
        )
    return session


def _serialize_session_state(db: Session, session: RequestSession) -> dict:
    fields = get_ordered_active_fields(session)
    answers_map = get_answers_map(session)

    answers_by_key: dict[str, str] = {}
    serialized_fields = []
    for idx, f in enumerate(fields, start=1):
        ans = answers_map.get(f.id)
        val = (ans.normalized_value or ans.answer_value) if ans else ""
        if val:
            answers_by_key[f.field_key] = val
        serialized_fields.append(
            {
                "id": f.id,
                "step_number": idx,
                "field_key": f.field_key,
                "label_fil": f.label_fil,
                "label_en": f.label_en,
                "question_fil": f.question_fil,
                "question_en": f.question_en,
                "hint_fil": f.hint_fil,
                "hint_en": f.hint_en,
                "field_type": f.field_type,
                "is_required": f.is_required,
                "requires_confirmation": f.requires_confirmation,
                "validation_rules": f.validation_rules or {},
                "answer_value": ans.answer_value if ans else "",
                "normalized_value": ans.normalized_value if ans else "",
                "is_confirmed": ans.is_confirmed if ans else False,
            }
        )

    cross_issues = validate_cross_field_consistency(answers_by_key)
    return {
        "reference_code": session.reference_code,
        "status": session.status,
        "review_status": session.review_status,
        "language": session.language,
        "input_mode": session.input_mode,
        "template": {
            "id": session.template.id,
            "name": session.template.name,
            "version": session.template.version,
            "paper_size": session.template.paper_size,
            "is_sample_template": session.template.is_sample_template,
            "document_type_code": session.template.document_type.code,
            "document_name_fil": session.template.document_type.name_fil,
            "document_name_en": session.template.document_type.name_en,
        },
        "total_steps": len(fields),
        "fields": serialized_fields,
        "cross_field_issues": [
            {
                "field_key": i.field_key,
                "rule_code": i.rule_code,
                "severity": i.severity,
                "message_fil": i.message_fil,
                "message_en": i.message_en,
            }
            for i in cross_issues
        ],
        "has_generated_pdf": bool(
            session.generated_document
            and session.generated_document.file_path
            and session.status != "purged"
        ),
        "pdf_url": (
            f"/api/resident/sessions/{session.reference_code}/pdf"
            if session.generated_document and session.status != "purged"
            else None
        ),
    }


@router.get("/bootstrap")
def resident_bootstrap(db: Session = Depends(get_db)):
    doc_types = db.execute(
        select(DocumentType).where(DocumentType.is_active.is_(True)).order_by(DocumentType.id)
    ).scalars().all()
    labels = db.execute(select(SystemLabel)).scalars().all()

    active_templates = db.execute(
        select(FormTemplate).where(FormTemplate.is_active.is_(True))
    ).scalars().all()
    tpl_by_doc = {t.document_type_id: t for t in active_templates}

    return {
        "document_types": [
            {
                "id": dt.id,
                "code": dt.code,
                "name_fil": dt.name_fil,
                "name_en": dt.name_en,
                "description_fil": dt.description_fil,
                "description_en": dt.description_en,
                "has_active_template": dt.id in tpl_by_doc,
                "is_sample_template": tpl_by_doc[dt.id].is_sample_template if dt.id in tpl_by_doc else True,
            }
            for dt in doc_types
        ],
        "labels": {
            lbl.label_key: {"fil": lbl.text_fil, "en": lbl.text_en}
            for lbl in labels
        },
    }


@router.get("/requirements/{code}")
def get_requirements(code: str, db: Session = Depends(get_db)):
    dt = db.execute(
        select(DocumentType).where(DocumentType.code == code.strip().upper(), DocumentType.is_active.is_(True))
    ).scalar_one_or_none()
    if not dt:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Hindi mahanap ang uri ng dokumento.")

    reqs = db.execute(
        select(DocumentRequirement)
        .where(DocumentRequirement.document_type_id == dt.id, DocumentRequirement.is_active.is_(True))
        .order_by(DocumentRequirement.sort_order, DocumentRequirement.id)
    ).scalars().all()

    return {
        "document_type": {
            "code": dt.code,
            "name_fil": dt.name_fil,
            "name_en": dt.name_en,
        },
        "contains_placeholders": any(r.is_placeholder for r in reqs),
        "requirements": [
            {
                "id": r.id,
                "title_fil": r.title_fil,
                "title_en": r.title_en,
                "details_fil": r.details_fil,
                "details_en": r.details_en,
                "is_placeholder": r.is_placeholder,
            }
            for r in reqs
        ],
    }


@router.post("/sessions", status_code=status.HTTP_201_CREATED)
def create_session(
    body: CreateSessionRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    dt = db.execute(
        select(DocumentType).where(
            DocumentType.code == body.document_type_code.strip().upper(),
            DocumentType.is_active.is_(True),
        )
    ).scalar_one_or_none()
    if not dt:
        raise HTTPException(status_code=404, detail="Hindi mahanap ang uri ng dokumento.")

    tpl = db.execute(
        select(FormTemplate)
        .where(FormTemplate.document_type_id == dt.id, FormTemplate.is_active.is_(True))
        .order_by(FormTemplate.id.desc())
    ).scalars().first()
    if not tpl:
        raise HTTPException(status_code=404, detail="Walang aktibong template para sa dokumentong ito.")

    ref = _generate_reference_code()
    expires = datetime.now(timezone.utc) + timedelta(hours=settings.retention_hours)

    sess = RequestSession(
        reference_code=ref,
        template_id=tpl.id,
        language=body.language,
        input_mode=body.input_mode,
        status="in_progress",
        review_status="pending_review",
        expires_at=expires,
    )
    db.add(sess)
    db.flush()

    log_audit(
        db,
        actor_role="resident",
        action="RESIDENT_SESSION_STARTED",
        target_type="request_session",
        target_id=ref,
        details={"document_code": dt.code, "input_mode": body.input_mode, "language": body.language},
    )
    db.commit()

    loaded = _load_session_or_404(db, ref)
    return _serialize_session_state(db, loaded)


@router.get("/sessions/{reference_code}")
def get_session_state(reference_code: str, db: Session = Depends(get_db)):
    sess = _load_session_or_404(db, reference_code)
    if sess.status == "purged":
        raise HTTPException(status_code=410, detail="Ang session na ito ay tapos na at nilinis na para sa privacy.")
    return _serialize_session_state(db, sess)


@router.patch("/sessions/{reference_code}/mode")
def update_session_mode(
    reference_code: str,
    body: UpdateSessionModeRequest,
    db: Session = Depends(get_db),
):
    sess = _load_session_or_404(db, reference_code)
    if sess.status == "purged":
        raise HTTPException(status_code=410, detail="Hindi na maaaring baguhin ang session na ito.")
    if body.language:
        sess.language = body.language
    if body.input_mode:
        sess.input_mode = body.input_mode
    db.commit()
    return {"language": sess.language, "input_mode": sess.input_mode}


@router.post("/sessions/{reference_code}/normalize")
async def normalize_answer_preview(
    reference_code: str,
    body: NormalizeAnswerRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    """Normalize a spoken transcript into an editable confirmation candidate via Gemini AI (with fallback)."""
    sess = _load_session_or_404(db, reference_code)
    field = next((f for f in sess.template.fields if f.id == body.field_id and f.is_active), None)
    if not field:
        raise HTTPException(status_code=404, detail="Hindi mahanap ang tanong.")

    res = await analyze_spoken_answer_with_ai(
        raw_text=body.raw_text,
        field_key=field.field_key,
        field_label=field.label_en if sess.language == "en" else field.label_fil,
        field_type=field.field_type,
        question_text=field.question_en if sess.language == "en" else field.question_fil,
        validation_rules=field.validation_rules or {},
        requires_confirmation=field.requires_confirmation,
        settings=settings,
    )
    return {
        "raw_text": body.raw_text,
        "normalized_text": res.normalized_text,
        "confidence": res.confidence,
        "needs_confirmation": res.needs_confirmation,
        "needs_clarification": res.needs_clarification,
        "note_fil": res.note_fil,
        "note_en": res.note_en,
        "ai_used": res.ai_used,
        "ai_provider": res.ai_provider,
    }


@router.post("/sessions/{reference_code}/answer")
def submit_answer(
    reference_code: str,
    body: SubmitAnswerRequest,
    db: Session = Depends(get_db),
):
    sess = _load_session_or_404(db, reference_code)
    if sess.status == "purged":
        raise HTTPException(status_code=410, detail="Ang session ay nilinis na.")

    field = next((f for f in sess.template.fields if f.id == body.field_id and f.is_active), None)
    if not field:
        raise HTTPException(status_code=404, detail="Hindi mahanap ang tanong sa template.")

    val_result = validate_field_answer(
        field_key=field.field_key,
        field_type=field.field_type,
        is_required=field.is_required,
        validation_rules=field.validation_rules or {},
        raw_value=body.answer_value,
    )

    turn_num = len(sess.turns) + 1
    prompt_text = field.question_en if sess.language == "en" else field.question_fil
    db.add(
        ConversationTurn(
            session_id=sess.id,
            field_id=field.id,
            turn_number=turn_num,
            input_mode=body.input_mode,
            prompt_text=prompt_text,
            raw_transcript=body.raw_transcript,
            had_validation_error=not val_result.is_valid,
        )
    )

    # Clear old unresolved flags for this field
    for old_flag in list(sess.validation_flags):
        if old_flag.field_id == field.id and not old_flag.resolved:
            old_flag.resolved = True

    for issue in val_result.issues:
        db.add(
            ValidationFlag(
                session_id=sess.id,
                field_id=field.id,
                rule_code=issue.rule_code,
                severity=issue.severity,
                message_fil=issue.message_fil,
                message_en=issue.message_en,
                resolved=False,
            )
        )

    if not val_result.is_valid:
        db.commit()
        return {
            "accepted": False,
            "normalized_value": val_result.normalized_value,
            "issues": [
                {
                    "field_key": i.field_key,
                    "rule_code": i.rule_code,
                    "severity": i.severity,
                    "message_fil": i.message_fil,
                    "message_en": i.message_en,
                }
                for i in val_result.issues
            ],
        }

    existing_ans = db.execute(
        select(FormAnswer).where(FormAnswer.session_id == sess.id, FormAnswer.field_id == field.id)
    ).scalar_one_or_none()
    if existing_ans:
        existing_ans.answer_value = body.answer_value.strip()
        existing_ans.normalized_value = val_result.normalized_value
        existing_ans.is_confirmed = bool(body.is_confirmed)
    else:
        db.add(
            FormAnswer(
                session_id=sess.id,
                field_id=field.id,
                answer_value=body.answer_value.strip(),
                normalized_value=val_result.normalized_value,
                is_confirmed=bool(body.is_confirmed),
            )
        )

    # Commit and expire cached relationships so newly inserted answers are reloaded
    db.commit()
    db.expire_all()

    reloaded = _load_session_or_404(db, reference_code)
    fields = get_ordered_active_fields(reloaded)
    ans_map = get_answers_map(reloaded)
    all_required_done = all(
        (not f.is_required) or (f.id in ans_map and bool((ans_map[f.id].answer_value or "").strip()))
        for f in fields
    )
    if all_required_done and reloaded.status == "in_progress":
        reloaded.status = "ready_for_review"
        db.commit()
        db.expire_all()
        reloaded = _load_session_or_404(db, reference_code)

    state = _serialize_session_state(db, reloaded)
    return {
        "accepted": True,
        "normalized_value": val_result.normalized_value,
        "issues": [
            {
                "field_key": i.field_key,
                "rule_code": i.rule_code,
                "severity": i.severity,
                "message_fil": i.message_fil,
                "message_en": i.message_en,
            }
            for i in val_result.issues
        ],
        "session": state,
    }


@router.post("/sessions/{reference_code}/generate-pdf")
def generate_pdf_for_session(
    reference_code: str,
    body: GeneratePdfRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    if not body.confirmed_by_resident:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Kinakailangan po muna ang inyong kumpirmasyon bago gumawa ng request form.",
        )

    sess = _load_session_or_404(db, reference_code)
    if sess.status == "purged":
        raise HTTPException(status_code=410, detail="Ang session ay tapos na at nilinis na.")

    fields = get_ordered_active_fields(sess)
    ans_map = get_answers_map(sess)

    missing_fields = []
    answers_by_key = {}
    for f in fields:
        ans = ans_map.get(f.id)
        val = ((ans.normalized_value or ans.answer_value) if ans else "").strip()
        if f.is_required and not val:
            missing_fields.append(f.label_fil if sess.language == "fil" else f.label_en)
        if val:
            answers_by_key[f.field_key] = val

    if missing_fields:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Pakisuri po ang inyong sagot. May kulang na impormasyon: {', '.join(missing_fields)}",
        )

    cross_errors = [i for i in validate_cross_field_consistency(answers_by_key) if i.severity == "error"]
    if cross_errors:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=cross_errors[0].message_fil if sess.language == "fil" else cross_errors[0].message_en,
        )

    out_path, file_name, sha256, is_sample = generate_request_pdf(sess, settings)

    existing_doc = db.execute(
        select(GeneratedDocument).where(GeneratedDocument.session_id == sess.id)
    ).scalar_one_or_none()
    if existing_doc:
        existing_doc.file_name = file_name
        existing_doc.file_path = str(out_path)
        existing_doc.sha256_hash = sha256
        existing_doc.is_sample_output = is_sample
        existing_doc.generated_at = datetime.now(timezone.utc)
        existing_doc.purged_at = None
    else:
        db.add(
            GeneratedDocument(
                session_id=sess.id,
                template_id=sess.template_id,
                file_name=file_name,
                file_path=str(out_path),
                sha256_hash=sha256,
                is_sample_output=is_sample,
            )
        )

    sess.status = "generated"
    log_audit(
        db,
        actor_role="resident",
        action="REQUEST_PDF_GENERATED",
        target_type="request_session",
        target_id=sess.reference_code,
        details={"is_sample_output": is_sample, "sha256": sha256[:12]},
    )
    db.commit()

    return {
        "reference_code": sess.reference_code,
        "file_name": file_name,
        "is_sample_output": is_sample,
        "pdf_url": f"/api/resident/sessions/{sess.reference_code}/pdf",
        "message_fil": "Matagumpay na nagawa ang inyong request form!",
        "message_en": "Your request form has been generated successfully!",
    }


@router.get("/sessions/{reference_code}/pdf")
def view_resident_pdf(reference_code: str, db: Session = Depends(get_db)):
    sess = _load_session_or_404(db, reference_code)
    if sess.status == "purged" or not sess.generated_document or not sess.generated_document.file_path:
        raise HTTPException(status_code=404, detail="Hindi na available ang PDF file.")

    pdf_path = Path(sess.generated_document.file_path)
    if not pdf_path.is_file():
        raise HTTPException(status_code=404, detail="Hindi mahanap ang PDF file sa storage.")

    return FileResponse(
        path=pdf_path,
        media_type="application/pdf",
        filename=sess.generated_document.file_name,
        content_disposition_type="inline",
    )


@router.post("/sessions/{reference_code}/feedback", status_code=status.HTTP_201_CREATED)
def submit_resident_feedback(
    reference_code: str,
    body: ResidentFeedbackRequest,
    db: Session = Depends(get_db),
):
    sess = _load_session_or_404(db, reference_code)
    db.add(
        Feedback(
            session_id=sess.id,
            source_role="resident",
            rating=body.rating,
            ease_label=body.ease_label,
            comment=(body.comment or "").strip() or None,
        )
    )
    log_audit(
        db,
        actor_role="resident",
        action="RESIDENT_FEEDBACK_SUBMITTED",
        target_type="request_session",
        target_id=sess.reference_code,
        details={"rating": body.rating, "ease_label": body.ease_label},
    )
    db.commit()
    return {"ok": True}


@router.post("/sessions/{reference_code}/finish")
def finish_resident_session(
    reference_code: str,
    purge_now: bool = Query(default=False),
    db: Session = Depends(get_db),
):
    sess = _load_session_or_404(db, reference_code)
    if purge_now:
        purge_session_personal_data(db, sess, actor_role="resident", reason="resident_requested_immediate_clear")
    else:
        log_audit(
            db,
            actor_role="resident",
            action="RESIDENT_KIOSK_COMPLETED",
            target_type="request_session",
            target_id=sess.reference_code,
            details={"status": sess.status},
        )
    db.commit()
    return {"ok": True, "purged": purge_now}
