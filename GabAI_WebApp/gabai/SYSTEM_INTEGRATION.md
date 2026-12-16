# GabAI — System Integration Inspection Guide

Use this guide when inspecting **GabAI** on another laptop.

---

## 1. Quick Launch on Another Windows Laptop

1. Extract `GabAI-capstone.zip` to a folder (e.g., `Desktop\gabai`).
2. Ensure **Python 3.11+** is installed (*"Add Python to PATH"* enabled).
3. Double-click **`setup_and_run.bat`**:
   - Creates `.venv` automatically.
   - Installs dependencies from `requirements.txt`.
   - Copies `.env.example` to `.env` if missing.
   - Starts FastAPI + Uvicorn at `http://127.0.0.1:8000`.
4. Open in a browser:
   - **Resident Kiosk:** `http://127.0.0.1:8000/`
   - **Staff / Admin Login:** `http://127.0.0.1:8000/login`
     - Default seeded Admin: `admin` / `ChangeMeAdmin!2026`
     - Default seeded Staff: `staff1` / `ChangeMeStaff!2026`
5. Run automated integration tests in PowerShell:
   ```powershell
   .venv\Scripts\python.exe -m pytest -v
   ```

---

## 2. System Integration Map

| Layer | Integration Target | Key Files |
|---|---|---|
| **Frontend Kiosk & Portals** | Browser HTML5/CSS3/ES6 JS communicating with FastAPI JSON endpoints | `app/static/index.html`, `app/static/js/resident-app.js`, `app/static/staff.html`, `app/static/admin.html` |
| **Voice Input / Output** | Web Speech API (`fil-PH` / `en-PH`) + `SpeechSynthesis` TTS + optional Whisper (`/api/voice/transcribe`, in-memory only) | `app/static/js/voice-engine.js`, `app/routers/voice.py`, `app/services/voice.py` |
| **AI Extraction & Normalization** | Google Gemini REST `v1beta` (`gemini-2.5-flash`) with deterministic Filipino/English NLP fallback | `app/services/ai_assistant.py`, `app/services/nlp_normalizer.py`, `app/routers/resident.py` |
| **Validation Engine** | Single-field rules (`date`, `number`, `phone`, `address`, `select`) + cross-field consistency checks | `app/services/validator.py` |
| **Database Layer** | `psycopg 3` (raw SQL, PostgreSQL-only) + PostgreSQL DDL/Seed (`14` normalized tables including `system_labels`) | `app/db.py`, `database/schema.sql`, `database/seed.sql` |
| **PDF Generation** | ReportLab + `pypdf` coordinate overlay onto official PDFs or sample layout fallback | `app/services/pdf_generator.py` |
| **Security, RBAC & Privacy** | `bcrypt` password hashing, signed `HttpOnly` cookies, `X-CSRF-Token`, role guards (`staff` / `admin`), PII retention purge | `app/security.py`, `app/services/cleanup.py`, `app/services/audit.py` |

---

## 3. Verifying Live External Integrations (Optional)

- **Live Google Gemini AI:** Open `.env`, set `GEMINI_API_KEY=<your-google-ai-studio-key>`, restart the server, and check `/admin` -> **Reports & Cleanup** -> `AI Normalization Engine: Connected (gemini · gemini-2.5-flash)`.
- **Live PostgreSQL Database:** Create database `gabai_db` in PostgreSQL, set `DATABASE_URL=postgresql+psycopg://postgres:<password>@localhost:5432/gabai_db` in `.env`, and run:
  ```powershell
  .venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
  ```
- **Official CCRO PDF Templates:** Log in at `/login` as `admin`, open **Form Templates & Fields**, upload the official blank `.pdf` for Form 1A/2A/3A, and adjust field coordinates (`pdf_layout`).
