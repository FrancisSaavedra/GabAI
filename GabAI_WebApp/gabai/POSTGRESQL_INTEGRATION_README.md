# GabAI PostgreSQL integration starter

## What changed
- Preserved the existing frontend, routers, services, and tests; the data layer uses raw `psycopg` (PostgreSQL only).
- Added `start_gabai_postgresql.bat`, which uses `DATABASE_URL` from `.env` and does not force SQLite.
- Configured the PostgreSQL connections with `search_path=gabai_app,public`, so the application's unqualified tables are isolated in `gabai_app`; the existing DBA schema `gabai` is not shadowed or modified.
- Added `database/create_gabai_app_schema.sql` to create the application schema.

## Important limitation
This is a safe schema-isolation integration, not a completed semantic mapping between every application table and every DBA table. The application currently has its own table set (raw SQL DDL). Its tables will coexist in `gabai_app`; the DBA objects remain in `gabai`. Cross-schema audit integration and role/grant hardening still require a separate reviewed migration.

## Setup
1. Extract this ZIP into a NEW folder. Keep the original project and ZIP unchanged.
2. Back up the existing PostgreSQL database using pgAdmin (Custom format).
3. In pgAdmin, connect to the existing GabAI database as its owner/admin and run `database/create_gabai_app_schema.sql`.
4. Copy `.env.example` to `.env`. Set `DATABASE_URL` to `postgresql+psycopg://DB_USER:URL_ENCODED_PASSWORD@localhost:5432/DB_NAME`. Use your actual database name/user. URL-encode special characters in the password. Set a new long random `SECRET_KEY`; change the seed passwords. Never share `.env`.
5. Run `setup_and_run.bat` once to create `.venv` and install dependencies. This script no longer forces SQLite.
6. Run `start_gabai_postgresql.bat`. Open `http://127.0.0.1:8000/health` and then `/`.
7. In pgAdmin, verify the app tables appear under `gabai_app`, while the original DBA tables remain under `gabai`.

## Database Administration (DBA) rubric
- **Criterion 2 — Indexes / query optimization:** FK, status, and timestamp
  columns are now indexed in both the application DDL (`app/db.py`) and
  `database/schema.sql` (all `CREATE INDEX IF NOT EXISTS`).
- **Criterion 1 — Bulk data via `generate_series()`:** run
  [`database/bulk_load_1m.sql`](database/bulk_load_1m.sql) to load ≥1,000,000
  rows into `gabai_app.conversation_turns` (idempotent / re-run safe):
  ```powershell
  psql "postgresql://<DB_USER>:<PASSWORD>@<HOST>:5432/<DB_NAME>" -v ON_ERROR_STOP=1 -f database/bulk_load_1m.sql
  ```
See [`database/README_DBA.md`](database/README_DBA.md) for the index list,
run/verify steps, and cleanup queries.

## Rollback
Stop the server and restore the backup if needed. Do not drop either schema as a casual rollback. The preview launcher (`start_gabai_preview.bat`) now binds to `127.0.0.1:8000` and uses the same `DATABASE_URL` from `.env`.

## Validation status
The archive edits are static source/configuration changes. They have not been run against your local PostgreSQL server because this environment cannot access your pgAdmin installation, local database credentials, or Windows machine. Run the setup and send any error output for diagnosis.
