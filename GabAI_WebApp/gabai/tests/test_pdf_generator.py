"""Unit tests for coordinate-based PDF generation."""

from pathlib import Path
from pypdf import PdfReader

from app.models import RequestSession
from app.services.pdf_generator import generate_request_pdf


def test_generate_sample_pdf_and_overlay_official_pdf(test_env, tmp_path: Path):
    client, SessionLocal, settings = test_env

    # Create resident session
    res = client.post(
        "/api/resident/sessions",
        json={"document_type_code": "FORM_1A", "language": "fil", "input_mode": "text"},
    )
    assert res.status_code == 201
    sess_data = res.json()
    ref = sess_data["reference_code"]

    # Fill sample answers
    sample_values = {
        "requester_full_name": "Elena Santos Villanueva",
        "relationship_to_owner": "Sarili (Self)",
        "document_owner_name": "Elena Santos Villanueva",
        "birth_date": "1959-04-12",
        "birth_place": "Santo Tomas, Batangas",
        "mother_maiden_name": "Rosario Mendoza Santos",
        "father_full_name": "Antonio Villanueva",
        "requester_address": "Brgy. Poblacion II, Santo Tomas City, Batangas",
        "purpose": "Senior Citizen ID / Benefits",
        "copies_requested": "2",
        "contact_number": "09171234567",
    }
    for fld in sess_data["fields"]:
        ans_res = client.post(
            f"/api/resident/sessions/{ref}/answer",
            json={
                "field_id": fld["id"],
                "answer_value": sample_values[fld["field_key"]],
                "input_mode": "text",
                "is_confirmed": True,
            },
        )
        assert ans_res.status_code == 200
        assert ans_res.json()["accepted"] is True

    # Generate PDF via service directly
    with SessionLocal() as db:
        from sqlalchemy import select
        from sqlalchemy.orm import joinedload
        from app.models import FormTemplate

        sess = (
            db.execute(
                select(RequestSession)
                .options(
                    joinedload(RequestSession.template).joinedload(FormTemplate.fields),
                    joinedload(RequestSession.template).joinedload(FormTemplate.document_type),
                    joinedload(RequestSession.answers),
                )
                .where(RequestSession.reference_code == ref)
            )
            .unique()
            .scalar_one()
        )
        out_path, file_name, sha256, is_sample = generate_request_pdf(sess, settings)
        assert out_path.is_file()
        assert is_sample is True
        assert len(sha256) == 64

        reader = PdfReader(str(out_path))
        extracted = "\n".join(page.extract_text() or "" for page in reader.pages)
        assert "Elena Santos Villanueva" in extracted
        assert "SAMPLE FORM TEMPLATE" in extracted


def test_overlay_onto_uploaded_official_pdf(test_env, tmp_path: Path):
    from reportlab.pdfgen import canvas
    from reportlab.lib.pagesizes import LETTER
    from sqlalchemy import select
    from sqlalchemy.orm import joinedload
    from app.models import FormTemplate

    client, SessionLocal, settings = test_env

    # Create a minimal mock official PDF template on disk
    official_pdf = tmp_path / "official_1a.pdf"
    c = canvas.Canvas(str(official_pdf), pagesize=LETTER)
    c.drawString(50, 740, "OFFICIAL CCRO BLANK FORM 1A")
    c.showPage()
    c.save()

    # Log in as admin and upload official PDF to template 1
    login_admin = client.post(
        "/api/auth/login",
        json={"username": settings.seed_admin_username, "password": settings.seed_admin_password},
    )
    assert login_admin.status_code == 200
    csrf = login_admin.json()["csrf_token"]

    tpls = client.get("/api/admin/templates").json()["items"]
    tpl_1a = next(t for t in tpls if t["document_code"] == "FORM_1A")

    with open(official_pdf, "rb") as f_pdf:
        up = client.post(
            f"/api/admin/templates/{tpl_1a['id']}/upload-pdf",
            headers={"X-CSRF-Token": csrf},
            files={"file": ("official_1a.pdf", f_pdf, "application/pdf")},
        )
    assert up.status_code == 200
    assert up.json()["is_sample_template"] is False

    # Create session and answer required fields
    sess_data = client.post(
        "/api/resident/sessions",
        json={"document_type_code": "FORM_1A", "language": "fil", "input_mode": "text"},
    ).json()
    ref = sess_data["reference_code"]
    sample_values = {
        "requester_full_name": "Mateo Reyes",
        "relationship_to_owner": "Sarili (Self)",
        "document_owner_name": "Mateo Reyes",
        "birth_date": "1956-08-21",
        "birth_place": "Santo Tomas, Batangas",
        "mother_maiden_name": "Lucia Garcia",
        "father_full_name": "Ramon Reyes",
        "requester_address": "Brgy. San Vicente, Santo Tomas City, Batangas",
        "purpose": "Senior Citizen ID / Benefits",
        "copies_requested": "1",
        "contact_number": "09181112222",
    }
    for fld in sess_data["fields"]:
        client.post(
            f"/api/resident/sessions/{ref}/answer",
            json={"field_id": fld["id"], "answer_value": sample_values[fld["field_key"]], "input_mode": "text", "is_confirmed": True},
        )

    gen = client.post(f"/api/resident/sessions/{ref}/generate-pdf", json={"confirmed_by_resident": True})
    assert gen.status_code == 200
    assert gen.json()["is_sample_output"] is False

    pdf_bytes = client.get(gen.json()["pdf_url"]).content
    out_file = tmp_path / "merged.pdf"
    out_file.write_bytes(pdf_bytes)
    text = "\n".join(p.extract_text() or "" for p in PdfReader(str(out_file)).pages)
    assert "OFFICIAL CCRO BLANK FORM 1A" in text
    assert "Mateo Reyes" in text
