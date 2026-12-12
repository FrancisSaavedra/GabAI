# GabAI PostgreSQL integration starter

## What changed
- Preserved the existing frontend, routers, services, models, tests and SQLite preview launcher.
- Added `start_gabai_postgresql.bat`, which uses `DATABASE_URL` from `.env` and does not force SQLite.
- Configured SQLAlchemy PostgreSQL connections with `search_path=gabai_app,public`, so the application's unqualified ORM tables are isolated in `gabai_app`; the existing DBA schema `gabai` is not shadowed or modified.
- Added `database/create_gabai_app_schema.sql` to create the application schema.

## Important limitation
This is a safe schema-isolation integration, not a completed semantic mapping between every application table and every DBA table. The application currently has its own ORM model set. Its tables will coexist in `gabai_app`; the DBA objects remain in `gabai`. Cross-schema audit integration and role/grant hardening still require a separate reviewed migration.

## Setup
1. Extract this ZIP into a NEW folder. Keep the original project and ZIP unchanged.
2. Back up the existing PostgreSQL database using pgAdmin (Custom format).
3. In pgAdmin, connect to the existing GabAI database as its owner/admin and run `database/create_gabai_app_schema.sql`.
4. Copy `.env.example` to `.env`. Set `DATABASE_URL` to `postgresql+psycopg://DB_USER:URL_ENCODED_PASSWORD@localhost:5432/DB_NAME`. Use your actual database name/user. URL-encode special characters in the password. Set a new long random `SECRET_KEY`; change the seed passwords. Never share `.env`.
5. Run `setup_and_run.bat` once to create `.venv` and install dependencies. This script no longer forces SQLite.
6. Run `start_gabai_postgresql.bat`. Open `http://127.0.0.1:8000/health` and then `/`.
7. In pgAdmin, verify the app tables appear under `gabai_app`, while the original DBA tables remain under `gabai`.

## Rollback
Stop the server and restore the backup if needed. Do not drop either schema as a casual rollback. The original SQLite preview launcher remains available and still uses its own SQLite database.

## Validation status
The archive edits are static source/configuration changes. They have not been run against your local PostgreSQL server because this environment cannot access your pgAdmin installation, local database credentials, or Windows machine. Run the setup and send any error output for diagnosis.
