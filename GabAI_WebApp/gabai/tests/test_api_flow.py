"""End-to-end API tests covering resident flow, RBAC, staff review, admin CRUD, and privacy cleanup."""


def test_full_resident_to_staff_to_privacy_cleanup_flow(test_env):
    client, _, settings = test_env

    # 1. Bootstrap & requirements
    boot = client.get("/api/resident/bootstrap")
    assert boot.status_code == 200
    assert len(boot.json()["document_types"]) == 3

    reqs = client.get("/api/resident/requirements/FORM_2A")
    assert reqs.status_code == 200
    assert reqs.json()["contains_placeholders"] is True

    # 2. Start Form 2A session
    sess_res = client.post(
        "/api/resident/sessions",
        json={"document_type_code": "FORM_2A", "language": "fil", "input_mode": "voice"},
    )
    assert sess_res.status_code == 201
    sess = sess_res.json()
    ref = sess["reference_code"]

    # 3. Preview speech normalization for date
    date_fld = next(f for f in sess["fields"] if f["field_key"] == "death_date")
    norm_res = client.post(
        f"/api/resident/sessions/{ref}/normalize",
        json={"field_id": date_fld["id"], "raw_text": "Nobyembre 2, 2021 po"},
    )
    assert norm_res.status_code == 200
    assert norm_res.json()["normalized_text"] == "2021-11-02"
    assert norm_res.json()["needs_confirmation"] is True

    # 4. Submit all required Form 2A answers
    answers = {
        "requester_full_name": "Lourdes Cruz Bautista",
        "relationship_to_owner": "Asawa (Spouse)",
        "deceased_full_name": "Roberto Bautista",
        "death_date": "2021-11-02",
        "death_place": "Santo Tomas City, Batangas",
        "requester_address": "Brgy. San Roque, Santo Tomas City, Batangas",
        "purpose": "SSS / GSIS / Pension",
        "copies_requested": "1",
        "contact_number": "09171234567",
    }
    last_resp = None
    for f in sess["fields"]:
        r = client.post(
            f"/api/resident/sessions/{ref}/answer",
            json={
                "field_id": f["id"],
                "answer_value": answers[f["field_key"]],
                "input_mode": "text",
                "is_confirmed": True,
            },
        )
        assert r.status_code == 200
        assert r.json()["accepted"] is True
        last_resp = r.json()

    # Verify newly inserted optional contact_number appears immediately in returned session state
    contact_fld = next(f for f in last_resp["session"]["fields"] if f["field_key"] == "contact_number")
    assert contact_fld["answer_value"] == "09171234567"

    # 5. Confirm & generate PDF
    gen = client.post(
        f"/api/resident/sessions/{ref}/generate-pdf",
        json={"confirmed_by_resident": True},
    )
    assert gen.status_code == 200
    pdf_resp = client.get(gen.json()["pdf_url"])
    assert pdf_resp.status_code == 200
    assert pdf_resp.headers["content-type"].startswith("application/pdf")

    # 6. Resident feedback & finish
    fb = client.post(
        f"/api/resident/sessions/{ref}/feedback",
        json={"rating": 5, "ease_label": "Madali", "comment": "Malinaw po ang boses."},
    )
    assert fb.status_code == 201

    # 7. Unauthenticated access to staff/admin must fail
    assert client.get("/api/staff/dashboard").status_code == 401
    assert client.get("/api/admin/users").status_code == 401

    # 8. Login as staff and verify RBAC (can review, cannot access admin)
    login_staff = client.post(
        "/api/auth/login",
        json={"username": settings.seed_staff_username, "password": settings.seed_staff_password},
    )
    assert login_staff.status_code == 200
    staff_csrf = login_staff.json()["csrf_token"]

    assert client.get("/api/admin/users").status_code == 403

    # CSRF required for staff review mutation
    no_csrf = client.patch(
        f"/api/staff/requests/{ref}/review",
        json={"review_status": "reviewed", "staff_notes": "Verified"},
    )
    assert no_csrf.status_code == 403

    ok_review = client.patch(
        f"/api/staff/requests/{ref}/review",
        headers={"X-CSRF-Token": staff_csrf},
        json={"review_status": "reviewed", "staff_notes": "Printed form checked at Window 2"},
    )
    assert ok_review.status_code == 200

    # 9. Login as admin and purge session personal data
    client.post("/api/auth/logout", headers={"X-CSRF-Token": staff_csrf})
    login_admin = client.post(
        "/api/auth/login",
        json={"username": settings.seed_admin_username, "password": settings.seed_admin_password},
    )
    assert login_admin.status_code == 200
    admin_csrf = login_admin.json()["csrf_token"]

    purge_res = client.post(
        f"/api/admin/sessions/{ref}/purge",
        headers={"X-CSRF-Token": admin_csrf},
    )
    assert purge_res.status_code == 200
    assert purge_res.json()["purged"] is True

    # PDF must now return 404 (purged) while anonymous session metadata stays visible
    assert client.get(f"/api/resident/sessions/{ref}/pdf").status_code == 404
    assert client.get(f"/api/staff/requests/{ref}").json()["status"] == "purged"


def test_pages_voice_status_and_admin_crud(test_env):
    client, _, settings = test_env

    # Static HTML routes load cleanly
    for path in ["/", "/login", "/staff", "/admin", "/health"]:
        resp = client.get(path)
        assert resp.status_code == 200

    # Voice status & ephemeral transcribe endpoint when STT_PROVIDER=none
    vs = client.get("/api/voice/status")
    assert vs.status_code == 200
    assert vs.json()["browser_web_speech_supported"] is True

    vt = client.post(
        "/api/voice/transcribe",
        files={"audio": ("clip.webm", b"fake-audio-bytes", "audio/webm")},
        data={"language": "fil"},
    )
    assert vt.status_code == 200
    assert vt.json()["supported"] is False

    # Admin login & CRUD checks (reports, labels, requirements, staff user creation)
    login_admin = client.post(
        "/api/auth/login",
        json={"username": settings.seed_admin_username, "password": settings.seed_admin_password},
    )
    assert login_admin.status_code == 200
    csrf = login_admin.json()["csrf_token"]

    assert client.get("/api/admin/reports").status_code == 200
    labels = client.get("/api/admin/labels").json()["items"]
    assert len(labels) >= 10

    new_user = client.post(
        "/api/admin/users",
        headers={"X-CSRF-Token": csrf},
        json={
            "username": "staff_new",
            "full_name": "New CCRO Staff",
            "email": "newstaff@santotomas-ccro.local",
            "password": "StrongPassword!2026",
            "role_name": "staff",
        },
    )
    assert new_user.status_code == 201

    cleanup = client.post("/api/admin/cleanup", headers={"X-CSRF-Token": csrf})
    assert cleanup.status_code == 200


def test_form_1a_validation_and_contact_number_persistence(test_env):
    client, _, _ = test_env

    reqs = client.get("/api/resident/requirements/FORM_1A")
    assert reqs.status_code == 200
    assert len(reqs.json()["requirements"]) >= 1
    assert "[SAMPLE PLACEHOLDER]" not in reqs.json()["requirements"][0]["title_en"]

    sess = client.post(
        "/api/resident/sessions",
        json={"document_type_code": "FORM_1A", "language": "en", "input_mode": "text"},
    ).json()
    ref = sess["reference_code"]
    by_key = {f["field_key"]: f for f in sess["fields"]}

    # 1. Negative copies must fail
    neg = client.post(
        f"/api/resident/sessions/{ref}/answer",
        json={"field_id": by_key["copies_requested"]["id"], "answer_value": "-1", "input_mode": "text"},
    )
    assert neg.status_code == 200
    assert neg.json()["accepted"] is False

    # 2. Incomplete birth_place must fail; city, province passes
    bad_bp = client.post(
        f"/api/resident/sessions/{ref}/answer",
        json={"field_id": by_key["birth_place"]["id"], "answer_value": "Santo Tomas", "input_mode": "text"},
    )
    assert bad_bp.json()["accepted"] is False

    # 3. Incomplete requester_address must fail; barangay, city, province passes
    bad_addr = client.post(
        f"/api/resident/sessions/{ref}/answer",
        json={"field_id": by_key["requester_address"]["id"], "answer_value": "Santo Tomas, Batangas", "input_mode": "text"},
    )
    assert bad_addr.json()["accepted"] is False

    valid_answers = {
        "requester_full_name": "Elena Santos",
        "relationship_to_owner": "Sarili (Self)",
        "document_owner_name": "Elena Santos",
        "birth_date": "1960-03-15",
        "birth_place": "Santo Tomas, Batangas",
        "mother_maiden_name": "Rosa Mendoza",
        "father_full_name": "Pedro Santos",
        "requester_address": "Brgy. Poblacion I, Santo Tomas City, Batangas",
        "purpose": "Senior Citizen ID / Benefits",
        "copies_requested": "2",
        "contact_number": "09171234567",
    }
    last_payload = None
    for f in sess["fields"]:
        resp = client.post(
            f"/api/resident/sessions/{ref}/answer",
            json={
                "field_id": f["id"],
                "answer_value": valid_answers[f["field_key"]],
                "input_mode": "text",
                "is_confirmed": True,
            },
        )
        assert resp.status_code == 200
        assert resp.json()["accepted"] is True
        last_payload = resp.json()

    contact_state = next(f for f in last_payload["session"]["fields"] if f["field_key"] == "contact_number")
    assert contact_state["answer_value"] == "09171234567"

    gen = client.post(f"/api/resident/sessions/{ref}/generate-pdf", json={"confirmed_by_resident": True})
    assert gen.status_code == 200
