"""Public Resident / Senior Citizen kiosk API endpoints."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import secrets

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import FileResponse

from app.config import Settings, get_settings
from app.db import Row, fetch_all, fetch_one, get_db, insert_returning_id, load_session_bundle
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
from app.services.nlp_normalizer import is_skip_phrase
from app.services.pdf_generator import generate_request_pdf
from app.services.validator import validate_cross_field_consistency, validate_field_answer

router = APIRouter(prefix="/api/resident", tags=["resident"])


def _generate_reference_code() -> str:
    year = datetime.now(timezone.utc).year
    suffix = secrets.token_hex(3).upper()
    return f"GAB-{year}-{suffix}"


def _load_session_or_404(conn: psycopg.Connection, reference_code: str) -> Row:
    session = load_session_bundle(conn, reference_code)
    if not session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Hindi mahanap ang request session.",
        )
    return session


def _serialize_session_state(session: Row) -> dict:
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
def resident_bootstrap(conn: psycopg.Connection = Depends(get_db)):
    doc_types = fetch_all(
        conn, "SELECT * FROM document_types WHERE is_active = true ORDER BY id"
    )
    labels = fetch_all(conn, "SELECT * FROM system_labels")

    active_templates = fetch_all(
        conn, "SELECT * FROM form_templates WHERE is_active = true"
    )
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
def get_requirements(code: str, conn: psycopg.Connection = Depends(get_db)):
    dt = fetch_one(
        conn,
        "SELECT * FROM document_types WHERE code = %s AND is_active = true",
        (code.strip().upper(),),
    )
    if not dt:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Hindi mahanap ang uri ng dokumento.")

    reqs = fetch_all(
        conn,
        """
        SELECT * FROM document_requirements
        WHERE document_type_id = %s AND is_active = true
        ORDER BY sort_order, id
        """,
        (dt.id,),
    )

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
    conn: psycopg.Connection = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    dt = fetch_one(
        conn,
        "SELECT * FROM document_types WHERE code = %s AND is_active = true",
        (body.document_type_code.strip().upper(),),
    )
    if not dt:
        raise HTTPException(status_code=404, detail="Hindi mahanap ang uri ng dokumento.")

    tpl = fetch_one(
        conn,
        """
        SELECT * FROM form_templates
        WHERE document_type_id = %s AND is_active = true
        ORDER BY id DESC LIMIT 1
        """,
        (dt.id,),
    )
    if not tpl:
        raise HTTPException(status_code=404, detail="Walang aktibong template para sa dokumentong ito.")

    ref = _generate_reference_code()
    expires = datetime.now(timezone.utc) + timedelta(hours=settings.retention_hours)

    insert_returning_id(
        conn,
        """
        INSERT INTO request_sessions
            (reference_code, template_id, language, input_mode, status, review_status,
             expires_at, created_at, updated_at)
        VALUES (%s, %s, %s, %s, 'in_progress', 'pending_review', %s, now(), now())
        RETURNING id
        """,
        (ref, tpl.id, body.language, body.input_mode, expires),
    )

    log_audit(
        conn,
        actor_role="resident",
        action="RESIDENT_SESSION_STARTED",
        target_type="request_session",
        target_id=ref,
        details={"document_code": dt.code, "input_mode": body.input_mode, "language": body.language},
    )
    conn.commit()

    loaded = _load_session_or_404(conn, ref)
    return _serialize_session_state(loaded)


@router.get("/sessions/{reference_code}")
def get_session_state(reference_code: str, conn: psycopg.Connection = Depends(get_db)):
    sess = _load_session_or_404(conn, reference_code)
    if sess.status == "purged":
        raise HTTPException(status_code=410, detail="Ang session na ito ay tapos na at nilinis na para sa privacy.")
    return _serialize_session_state(sess)


@router.patch("/sessions/{reference_code}/mode")
def update_session_mode(
    reference_code: str,
    body: UpdateSessionModeRequest,
    conn: psycopg.Connection = Depends(get_db),
):
    sess = _load_session_or_404(conn, reference_code)
    if sess.status == "purged":
        raise HTTPException(status_code=410, detail="Hindi na maaaring baguhin ang session na ito.")
    language = body.language or sess.language
    input_mode = body.input_mode or sess.input_mode
    conn.execute(
        "UPDATE request_sessions SET language = %s, input_mode = %s, updated_at = now() WHERE id = %s",
        (language, input_mode, sess.id),
    )
    conn.commit()
    return {"language": language, "input_mode": input_mode}


@router.post("/sessions/{reference_code}/normalize")
async def normalize_answer_preview(
    reference_code: str,
    body: NormalizeAnswerRequest,
    conn: psycopg.Connection = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    """Normalize a spoken transcript into an editable confirmation candidate via Gemini AI (with fallback)."""
    sess = _load_session_or_404(conn, reference_code)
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
    conn: psycopg.Connection = Depends(get_db),
):
    sess = _load_session_or_404(conn, reference_code)
    if sess.status == "purged":
        raise HTTPException(status_code=410, detail="Ang session ay nilinis na.")

    field = next((f for f in sess.template.fields if f.id == body.field_id and f.is_active), None)
    if not field:
        raise HTTPException(status_code=404, detail="Hindi mahanap ang tanong sa template.")

    effective_value = body.answer_value
    if field.field_key == "contact_number" and is_skip_phrase(effective_value):
        effective_value = ""

    val_result = validate_field_answer(
        field_key=field.field_key,
        field_type=field.field_type,
        is_required=field.is_required,
        validation_rules=field.validation_rules or {},
        raw_value=effective_value,
    )

    turn_num = len(sess.turns) + 1
    prompt_text = field.question_en if sess.language == "en" else field.question_fil
    conn.execute(
        """
        INSERT INTO conversation_turns
            (session_id, field_id, turn_number, input_mode, prompt_text, raw_transcript,
             had_validation_error, created_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s, now())
        """,
        (sess.id, field.id, turn_num, body.input_mode, prompt_text, body.raw_transcript, not val_result.is_valid),
    )

    conn.execute(
        """
        UPDATE validation_flags SET resolved = true
        WHERE session_id = %s AND field_id = %s AND resolved = false
        """,
        (sess.id, field.id),
    )

    for issue in val_result.issues:
        conn.execute(
            """
            INSERT INTO validation_flags
                (session_id, field_id, rule_code, severity, message_fil, message_en, resolved, created_at)
            VALUES (%s, %s, %s, %s, %s, %s, false, now())
            """,
            (sess.id, field.id, issue.rule_code, issue.severity, issue.message_fil, issue.message_en),
        )

    if not val_result.is_valid:
        conn.commit()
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

    conn.execute(
        """
        INSERT INTO form_answers
            (session_id, field_id, answer_value, normalized_value, is_confirmed, updated_at)
        VALUES (%s, %s, %s, %s, %s, now())
        ON CONFLICT (session_id, field_id) DO UPDATE SET
            answer_value = EXCLUDED.answer_value,
            normalized_value = EXCLUDED.normalized_value,
            is_confirmed = EXCLUDED.is_confirmed,
            updated_at = now()
        """,
        (
            sess.id,
            field.id,
            effective_value.strip(),
            val_result.normalized_value,
            bool(body.is_confirmed),
        ),
    )

    conn.commit()

    reloaded = _load_session_or_404(conn, reference_code)
    fields = get_ordered_active_fields(reloaded)
    ans_map = get_answers_map(reloaded)
    all_required_done = all(
        (not f.is_required) or (f.id in ans_map and bool((ans_map[f.id].answer_value or "").strip()))
        for f in fields
    )
    if all_required_done and reloaded.status == "in_progress":
        conn.execute(
            "UPDATE request_sessions SET status = 'ready_for_review', updated_at = now() WHERE id = %s",
            (reloaded.id,),
        )
        conn.commit()
        reloaded = _load_session_or_404(conn, reference_code)

    state = _serialize_session_state(reloaded)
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
    conn: psycopg.Connection = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    if not body.confirmed_by_resident:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Kinakailangan po muna ang inyong kumpirmasyon bago gumawa ng request form.",
        )

    sess = _load_session_or_404(conn, reference_code)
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

    conn.execute(
        """
        INSERT INTO generated_documents
            (session_id, template_id, file_name, file_path, sha256_hash,
             is_sample_output, generated_at, purged_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s, NULL)
        ON CONFLICT (session_id) DO UPDATE SET
            template_id = EXCLUDED.template_id,
            file_name = EXCLUDED.file_name,
            file_path = EXCLUDED.file_path,
            sha256_hash = EXCLUDED.sha256_hash,
            is_sample_output = EXCLUDED.is_sample_output,
            generated_at = EXCLUDED.generated_at,
            purged_at = NULL
        """,
        (
            sess.id,
            sess.template_id,
            file_name,
            str(out_path),
            sha256,
            is_sample,
            datetime.now(timezone.utc),
        ),
    )

    conn.execute(
        "UPDATE request_sessions SET status = 'generated', updated_at = now() WHERE id = %s",
        (sess.id,),
    )
    log_audit(
        conn,
        actor_role="resident",
        action="REQUEST_PDF_GENERATED",
        target_type="request_session",
        target_id=sess.reference_code,
        details={"is_sample_output": is_sample, "sha256": sha256[:12]},
    )
    conn.commit()

    return {
        "reference_code": sess.reference_code,
        "file_name": file_name,
        "is_sample_output": is_sample,
        "pdf_url": f"/api/resident/sessions/{sess.reference_code}/pdf",
        "message_fil": "Matagumpay na nagawa ang inyong request form!",
        "message_en": "Your request form has been generated successfully!",
    }


@router.get("/sessions/{reference_code}/pdf")
def view_resident_pdf(reference_code: str, conn: psycopg.Connection = Depends(get_db)):
    sess = _load_session_or_404(conn, reference_code)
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
    conn: psycopg.Connection = Depends(get_db),
):
    sess = _load_session_or_404(conn, reference_code)
    conn.execute(
        """
        INSERT INTO feedback (session_id, source_role, rating, ease_label, comment, created_at)
        VALUES (%s, 'resident', %s, %s, %s, now())
        """,
        (sess.id, body.rating, body.ease_label, (body.comment or "").strip() or None),
    )
    log_audit(
        conn,
        actor_role="resident",
        action="RESIDENT_FEEDBACK_SUBMITTED",
        target_type="request_session",
        target_id=sess.reference_code,
        details={"rating": body.rating, "ease_label": body.ease_label},
    )
    conn.commit()
    return {"ok": True}


@router.post("/sessions/{reference_code}/finish")
def finish_resident_session(
    reference_code: str,
    purge_now: bool = Query(default=False),
    conn: psycopg.Connection = Depends(get_db),
):
    sess = _load_session_or_404(conn, reference_code)
    if purge_now:
        purge_session_personal_data(conn, sess, actor_role="resident", reason="resident_requested_immediate_clear")
    else:
        log_audit(
            conn,
            actor_role="resident",
            action="RESIDENT_KIOSK_COMPLETED",
            target_type="request_session",
            target_id=sess.reference_code,
            details={"status": sess.status},
        )
    conn.commit()
    return {"ok": True, "purged": purge_now}
