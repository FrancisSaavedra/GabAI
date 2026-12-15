-- GabAI DBA Schema — Role-Based Access Control (least privilege)
-- PostgreSQL 18 | schema: gabai | Run as a superuser (postgres)
--
-- Design:
--   NOLOGIN group roles  : gabai_admin, gabai_app, gabai_staff, gabai_auditor
--   LOGIN member role    : gabai_report_user (member of gabai_auditor)
--   Base tables          : accessible only to postgres (NO direct access for app roles)
--   Functions/procedures : EXECUTE granted only to the roles that need them
--   Views                : SELECT granted as the safe read path
--
-- IMPORTANT: change the demo password below before using this outside a classroom.

-- 1. Group roles (NOLOGIN = cannot connect directly; they are permission buckets)
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'gabai_admin') THEN
        CREATE ROLE gabai_admin NOLOGIN;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'gabai_app') THEN
        CREATE ROLE gabai_app NOLOGIN;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'gabai_staff') THEN
        CREATE ROLE gabai_staff NOLOGIN;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'gabai_auditor') THEN
        CREATE ROLE gabai_auditor NOLOGIN;
    END IF;
END
$$;

-- 2. Schema visibility (required before any object grants work)
GRANT USAGE ON SCHEMA gabai TO gabai_admin, gabai_app, gabai_staff, gabai_auditor;

-- 3. Function EXECUTE rights — differentiated by job role
GRANT EXECUTE ON FUNCTION gabai.fn_audit_action_report(timestamptz, timestamptz)         TO gabai_admin, gabai_auditor;
GRANT EXECUTE ON FUNCTION gabai.fn_get_session_summary(uuid)                            TO gabai_staff, gabai_admin;
GRANT EXECUTE ON FUNCTION gabai.fn_get_template_fields(character varying)               TO gabai_app;
GRANT EXECUTE ON FUNCTION gabai.fn_monthly_activity(integer)                            TO gabai_admin, gabai_auditor;
GRANT EXECUTE ON FUNCTION gabai.fn_search_sessions(character varying, timestamptz, timestamptz, integer) TO gabai_staff, gabai_admin, gabai_auditor;
-- fn_write_audit_log() is deliberately postgres-only (trigger function).

-- 4. Procedure EXECUTE rights — C/U/D split by responsibility
-- Application/session flow (gabai_app)
GRANT EXECUTE ON PROCEDURE gabai.sp_start_session(bigint, character varying, boolean, uuid) TO gabai_app;
GRANT EXECUTE ON PROCEDURE gabai.sp_save_response(uuid, bigint, text, text, boolean, character varying, text) TO gabai_app;
GRANT EXECUTE ON PROCEDURE gabai.sp_set_session_ready(uuid) TO gabai_app;
GRANT EXECUTE ON PROCEDURE gabai.sp_cancel_session(uuid) TO gabai_app;
GRANT EXECUTE ON PROCEDURE gabai.sp_print_and_purge(uuid) TO gabai_app;
GRANT EXECUTE ON PROCEDURE gabai.sp_register_generated_document(uuid, text, bigint) TO gabai_app;
GRANT EXECUTE ON PROCEDURE gabai.sp_submit_feedback(character varying, numeric, numeric, numeric, numeric, jsonb, character varying) TO gabai_app, gabai_staff;

-- Template/field/user administration (gabai_admin)
GRANT EXECUTE ON PROCEDURE gabai.sp_create_template(character varying, character varying, integer, text, bigint) TO gabai_admin;
GRANT EXECUTE ON PROCEDURE gabai.sp_update_template(bigint, character varying, text, boolean) TO gabai_admin;
GRANT EXECUTE ON PROCEDURE gabai.sp_delete_template(bigint) TO gabai_admin;
GRANT EXECUTE ON PROCEDURE gabai.sp_create_field(bigint, character varying, character varying, character varying, boolean, jsonb, smallint, numeric, numeric, numeric, numeric, integer, bigint) TO gabai_admin;
GRANT EXECUTE ON PROCEDURE gabai.sp_update_field(bigint, character varying, boolean, jsonb, smallint, numeric, numeric, numeric, numeric, integer, boolean) TO gabai_admin;
GRANT EXECUTE ON PROCEDURE gabai.sp_delete_field(bigint) TO gabai_admin;
GRANT EXECUTE ON PROCEDURE gabai.sp_create_user(character varying, character varying, character varying, text, bigint) TO gabai_admin;
GRANT EXECUTE ON PROCEDURE gabai.sp_set_user_active(bigint, boolean) TO gabai_admin;

-- Staff review (gabai_staff, also admin for oversight)
GRANT EXECUTE ON PROCEDURE gabai.sp_record_staff_review(uuid, bigint, character varying, character varying) TO gabai_staff, gabai_admin;

-- 5. Safe read paths: views only (never grant base-table SELECT to app roles)
GRANT SELECT ON gabai.v_active_templates TO gabai_admin, gabai_app, gabai_staff;
GRANT SELECT ON gabai.v_session_operational_summary TO gabai_admin, gabai_staff, gabai_auditor;

-- 6. A real LOGIN role that inherits the auditor's read/report rights
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'gabai_report_user') THEN
        CREATE ROLE gabai_report_user LOGIN PASSWORD 'CHANGE_ME_ReportReader!2026';
    END IF;
END
$$;
GRANT gabai_auditor TO gabai_report_user;

-- 7. Verification / demonstration queries (run manually, one at a time)
-- a) Login and inherited USAGE:
--      SELECT current_user, has_schema_privilege(current_user, 'gabai', 'USAGE');
-- b) ALLOWED — granted SECURITY DEFINER function:
--      SELECT * FROM gabai.fn_monthly_activity(6);
-- c) ALLOWED — granted view:
--      SELECT count(*) FROM gabai.v_session_operational_summary;
-- d) DENIED — direct base-table access:
--      SELECT count(*) FROM gabai.audit_log;   -- ERROR: permission denied
-- e) DENIED — a function not granted to this role:
--      SELECT * FROM gabai.fn_get_session_summary('00000000-0000-0000-0000-000000000000'::uuid);
-- f) REVOKE then re-GRANT to prove the control:
--      REVOKE EXECUTE ON FUNCTION gabai.fn_monthly_activity(integer) FROM gabai_auditor;
--      -- (as report user) SELECT * FROM gabai.fn_monthly_activity(6);  -- DENIED
--      GRANT EXECUTE ON FUNCTION gabai.fn_monthly_activity(integer) TO gabai_auditor;
--      -- (as report user) SELECT * FROM gabai.fn_monthly_activity(6);  -- ALLOWED again
