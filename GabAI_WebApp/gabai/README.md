# GabAI — City Civil Registrar's Office, Santo Tomas City, Batangas

**GabAI** is an accessible, senior-citizen-friendly web application designed to guide residents (aged 60+) through completing civil registry certified copy request forms (**Form 1A**, **Form 2A**, **Form 3A**) one question at a time via Filipino/Tagalog or English voice and text input, validating answers, and generating print-ready PDF forms.

> **Important Scope Notice:** GabAI prepares typed, print-ready request forms only. It does **not** automatically submit requests, process payments, connect to civil registry records, or verify document authenticity. Printed forms must still be presented to City Civil Registrar's Office staff for manual review and verification.

---

## Architecture & Tech Stack

- **Frontend:** Responsive HTML5, CSS3 (Senior-Friendly Design System: Deep Maroon `#800000`, Warm Cream `#FFF9F0`, Off-White `#F8F9FA`, Charcoal `#222222`, High Contrast mode, Adjustable Text Sizes), and modular Vanilla ES6 JavaScript.
- **Backend:** Python 3.11+ with **FastAPI**, **SQLAlchemy 2.0**, **Pydantic v2**, `bcrypt` password hashing, signed `HttpOnly` session cookies, and CSRF protection.
- **Database:** **PostgreSQL** (`database/schema.sql`, `database/seed.sql`, and automatic idempotent initialization on startup).
- **Voice & AI:**
  - **Text-to-Speech (TTS):** Browser `window.speechSynthesis` configured for Filipino (`fil-PH` / `tl-PH`) and English (`en-PH`) at a senior-friendly slower speaking rate.
  - **Speech-to-Text (STT):** Browser Web Speech API (`fil-PH` / `en-PH`) as primary client recognition, plus optional ephemeral in-memory server STT (`/api/voice/transcribe`) supporting OpenAI/Groq Whisper via environment variables. Audio recordings are **never** stored to disk or database.
  - **Dialogue & Normalization:** Structured one-question-at-a-time state machine (`app/services/dialogue.py`) + **Google Gemini API** (`app/services/ai_assistant.py`, configured via `GEMINI_API_KEY` in `.env`) for Filipino/English spoken answer extraction & normalization (dates, names, addresses) with a deterministic rule-based fallback (`app/services/nlp_normalizer.py`). Never invents personal information or auto-advances without resident confirmation.
- **PDF Generation:** **ReportLab** + **pypdf** (`app/services/pdf_generator.py`) supporting coordinate-based field placement over administrator-uploaded official PDF templates, plus clearly labeled **Sample Request Form Templates** for testing until official CCRO templates are uploaded.

---

## Prerequisites

1. **Python 3.11+** (recommended: Python 3.12)
2. **PostgreSQL 15+** (PostgreSQL 18 detected at `C:\Program Files\PostgreSQL\18`)

---

## Setup & Installation

### 1. Create the PostgreSQL Database

Open `psql` or pgAdmin and create the database:

```sql
CREATE DATABASE gabai_db;
```

*(Optional manual schema execution — the app also initializes and seeds idempotently on startup via `app/db.py`)*:

```bash
psql -U postgres -d gabai_db -f database/schema.sql
psql -U postgres -d gabai_db -f database/seed.sql
```

### 2. Create Virtual Environment & Install Dependencies

```powershell
cd C:\Users\yoshi\.gemini\antigravity\scratch\gabai
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 3. Configure `.env`

Copy `.env.example` to `.env` and set strong passwords & secrets:

```powershell
Copy-Item .env.example .env
```

Key variables in `.env`:
- `DATABASE_URL`: `postgresql+psycopg://postgres:<your_password>@localhost:5432/gabai_db`
- `SECRET_KEY`: Strong random string (at least 32 characters)
- `RETENTION_HOURS`: Hours before personal form answers and generated PDF files are purged (default `24`)
- `SEED_ADMIN_USERNAME` / `SEED_ADMIN_PASSWORD`: Initial admin account credentials (change before production!)
- `SEED_STAFF_USERNAME` / `SEED_STAFF_PASSWORD`: Initial staff account credentials (change before production!)
- `GEMINI_API_KEY` / `GEMINI_MODEL` *(recommended for AI)*: Google Gemini API key from Google AI Studio (`gemini-2.5-flash` default) used server-side for Filipino/English spoken answer extraction & normalization. Never exposed to frontend code.
- `STT_PROVIDER` / `STT_API_KEY` *(optional)*: Set to `openai` or `groq` if server-side Whisper transcription fallback is desired; never exposed to frontend.

### 4. Run the Application

```powershell
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Open in your browser:
- **Resident / Senior Citizen Kiosk:** `http://localhost:8000/`
- **Staff / Admin Login:** `http://localhost:8000/login`
- **Staff Dashboard:** `http://localhost:8000/staff`
- **Administrator Console:** `http://localhost:8000/admin`

---

## Replacing Sample Templates & Placeholder Requirements

By default, GabAI seeds clearly labeled **Sample Templates** (`Form 1A`, `Form 2A`, `Form 3A`) and **Placeholder Requirements** so no official City Civil Registrar form layout is fabricated.

To install the official Santo Tomas City Civil Registrar's Office forms:
1. Log in as Administrator (`/login` -> `/admin`).
2. Open **Form Templates & Fields**:
   - Upload the official blank `.pdf` template for Form 1A, Form 2A, or Form 3A.
   - Adjust each field's `pdf_layout` JSON (`page`, `x`, `y`, `width`, `font_size`, `align`) and `validation_rules`.
3. Open **Requirements**:
   - Replace the `[SAMPLE PLACEHOLDER]` items with the official office checklist and uncheck *"Mark as Placeholder Content"*.

---

## Database Administration (final project)

- `database/dba_roles.sql` — role-based access control for the `gabai` DBA schema
  (NOLOGIN group roles, differentiated function/procedure EXECUTE grants, view-only
  read paths, and a least-privilege `gabai_report_user` login). Run as a superuser.
  **Change the demo password before using outside a classroom.**
- **Safety copy:** a full logical backup was taken on 2026-12-15 with `pg_dump -Fc`
  to `C:\Users\franc\Downloads\GabAI_DB_Backups\GabAI_backup_2026-12-15.dump` and
  restored into a separate database **`gabai_backup`** (open it in pgAdmin). The
  original `GabAI` database is untouched. This is a point-in-time copy, not a live
  standby — see the HA runbook for streaming replication.
- `database/HA_RUNBOOK.md` — streaming-replication setup, monitoring, failure
  simulation, standby promotion, application reconnection, and failback. A full
  single-machine failover drill was **executed on 2026-12-15** (see the Execution Log
  in that file): the standby on port 5433 streamed from the primary, the primary was
  stopped, the standby was promoted with `pg_promote()`, and the app was reconnected by
  repointing `DATABASE_URL`. Post-drill state: **5433 is the active primary**, 5432 is
  stopped with stale data, and `.env` points to 5433. Failback is documented but not
  executed — never restart 5432 and repoint the app without rebuilding it as a standby.
- The admin **Reports & Cleanup** panel now shows a Monthly Activity table read directly
  from `gabai.fn_monthly_activity()` via `/api/admin/reports?months=6` — a real
  application integration of a DBA function.

---

## Running Automated Tests

```powershell
pytest -v
```

To run tests directly against a dedicated PostgreSQL test database:

```powershell
$env:TEST_DATABASE_URL="postgresql+psycopg://postgres:<password>@localhost:5432/gabai_test_db"
pytest -v
```
