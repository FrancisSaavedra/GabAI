-- GabAI PostgreSQL Database Schema
-- City Civil Registrar's Office, Santo Tomas City, Batangas
-- Normalized relational schema supporting resident sessions, configurable templates,
-- validation flags, coordinate-based PDF generation, staff review, admin control,
-- audit logging, and strict privacy retention cleanup.

CREATE TABLE IF NOT EXISTS roles (
    id SERIAL PRIMARY KEY,
    name VARCHAR(32) NOT NULL UNIQUE CHECK (name IN ('staff', 'admin')),
    description VARCHAR(255) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS staff_users (
    id SERIAL PRIMARY KEY,
    username VARCHAR(64) NOT NULL UNIQUE,
    full_name VARCHAR(150) NOT NULL,
    email VARCHAR(150) UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    role_id INTEGER NOT NULL REFERENCES roles(id) ON DELETE RESTRICT,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    last_login_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_staff_users_role_id ON staff_users(role_id);

CREATE TABLE IF NOT EXISTS document_types (
    id SERIAL PRIMARY KEY,
    code VARCHAR(32) NOT NULL UNIQUE,
    name_fil VARCHAR(150) NOT NULL,
    name_en VARCHAR(150) NOT NULL,
    description_fil TEXT NOT NULL,
    description_en TEXT NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS document_requirements (
    id SERIAL PRIMARY KEY,
    document_type_id INTEGER NOT NULL REFERENCES document_types(id) ON DELETE CASCADE,
    title_fil VARCHAR(200) NOT NULL,
    title_en VARCHAR(200) NOT NULL,
    details_fil TEXT NOT NULL,
    details_en TEXT NOT NULL,
    is_placeholder BOOLEAN NOT NULL DEFAULT TRUE,
    sort_order INTEGER NOT NULL DEFAULT 1,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_doc_requirements_type ON document_requirements(document_type_id, sort_order);

CREATE TABLE IF NOT EXISTS form_templates (
    id SERIAL PRIMARY KEY,
    document_type_id INTEGER NOT NULL REFERENCES document_types(id) ON DELETE RESTRICT,
    name VARCHAR(200) NOT NULL,
    version VARCHAR(32) NOT NULL DEFAULT '1.0-sample',
    paper_size VARCHAR(16) NOT NULL DEFAULT 'LETTER' CHECK (paper_size IN ('LETTER', 'LEGAL', 'A4')),
    official_pdf_path VARCHAR(500),
    is_sample_template BOOLEAN NOT NULL DEFAULT TRUE,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_by INTEGER REFERENCES staff_users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_form_templates_doc_type ON form_templates(document_type_id, is_active);

CREATE TABLE IF NOT EXISTS form_fields (
    id SERIAL PRIMARY KEY,
    template_id INTEGER NOT NULL REFERENCES form_templates(id) ON DELETE CASCADE,
    field_key VARCHAR(80) NOT NULL,
    label_fil VARCHAR(200) NOT NULL,
    label_en VARCHAR(200) NOT NULL,
    question_fil TEXT NOT NULL,
    question_en TEXT NOT NULL,
    hint_fil TEXT NOT NULL DEFAULT '',
    hint_en TEXT NOT NULL DEFAULT '',
    field_type VARCHAR(32) NOT NULL CHECK (field_type IN ('text', 'date', 'select', 'number', 'phone', 'address')),
    is_required BOOLEAN NOT NULL DEFAULT TRUE,
    requires_confirmation BOOLEAN NOT NULL DEFAULT TRUE,
    validation_rules JSONB NOT NULL DEFAULT '{}'::jsonb,
    pdf_layout JSONB NOT NULL DEFAULT '{}'::jsonb,
    sort_order INTEGER NOT NULL DEFAULT 1,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_template_field_key UNIQUE (template_id, field_key)
);

CREATE INDEX IF NOT EXISTS idx_form_fields_template_order ON form_fields(template_id, sort_order);

CREATE TABLE IF NOT EXISTS request_sessions (
    id SERIAL PRIMARY KEY,
    reference_code VARCHAR(32) NOT NULL UNIQUE,
    template_id INTEGER NOT NULL REFERENCES form_templates(id) ON DELETE RESTRICT,
    language VARCHAR(8) NOT NULL DEFAULT 'fil' CHECK (language IN ('fil', 'en')),
    input_mode VARCHAR(16) NOT NULL DEFAULT 'voice' CHECK (input_mode IN ('voice', 'text')),
    status VARCHAR(32) NOT NULL DEFAULT 'in_progress' CHECK (status IN ('in_progress', 'ready_for_review', 'generated', 'purged')),
    review_status VARCHAR(32) NOT NULL DEFAULT 'pending_review' CHECK (review_status IN ('pending_review', 'reviewed', 'needs_correction')),
    staff_notes TEXT,
    reviewed_by INTEGER REFERENCES staff_users(id) ON DELETE SET NULL,
    reviewed_at TIMESTAMPTZ,
    expires_at TIMESTAMPTZ NOT NULL,
    purged_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_request_sessions_status ON request_sessions(status, review_status);
CREATE INDEX IF NOT EXISTS idx_request_sessions_expires_at ON request_sessions(expires_at);

CREATE TABLE IF NOT EXISTS conversation_turns (
    id SERIAL PRIMARY KEY,
    session_id INTEGER NOT NULL REFERENCES request_sessions(id) ON DELETE CASCADE,
    field_id INTEGER REFERENCES form_fields(id) ON DELETE SET NULL,
    turn_number INTEGER NOT NULL,
    input_mode VARCHAR(16) NOT NULL CHECK (input_mode IN ('voice', 'text')),
    prompt_text TEXT NOT NULL,
    raw_transcript TEXT,
    had_validation_error BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_conv_turns_session ON conversation_turns(session_id, turn_number);

CREATE TABLE IF NOT EXISTS form_answers (
    id SERIAL PRIMARY KEY,
    session_id INTEGER NOT NULL REFERENCES request_sessions(id) ON DELETE CASCADE,
    field_id INTEGER NOT NULL REFERENCES form_fields(id) ON DELETE CASCADE,
    answer_value TEXT NOT NULL,
    normalized_value TEXT,
    is_confirmed BOOLEAN NOT NULL DEFAULT FALSE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_session_field_answer UNIQUE (session_id, field_id)
);

CREATE INDEX IF NOT EXISTS idx_form_answers_session ON form_answers(session_id);

CREATE TABLE IF NOT EXISTS validation_flags (
    id SERIAL PRIMARY KEY,
    session_id INTEGER NOT NULL REFERENCES request_sessions(id) ON DELETE CASCADE,
    field_id INTEGER REFERENCES form_fields(id) ON DELETE SET NULL,
    rule_code VARCHAR(64) NOT NULL,
    severity VARCHAR(16) NOT NULL DEFAULT 'error' CHECK (severity IN ('warning', 'error')),
    message_fil TEXT NOT NULL,
    message_en TEXT NOT NULL,
    resolved BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_validation_flags_session ON validation_flags(session_id, resolved);

CREATE TABLE IF NOT EXISTS generated_documents (
    id SERIAL PRIMARY KEY,
    session_id INTEGER NOT NULL UNIQUE REFERENCES request_sessions(id) ON DELETE CASCADE,
    template_id INTEGER NOT NULL REFERENCES form_templates(id) ON DELETE RESTRICT,
    file_name VARCHAR(255) NOT NULL,
    file_path VARCHAR(500),
    sha256_hash VARCHAR(64) NOT NULL,
    is_sample_output BOOLEAN NOT NULL DEFAULT TRUE,
    generated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    purged_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS feedback (
    id SERIAL PRIMARY KEY,
    session_id INTEGER NOT NULL REFERENCES request_sessions(id) ON DELETE CASCADE,
    source_role VARCHAR(16) NOT NULL CHECK (source_role IN ('resident', 'staff')),
    rating SMALLINT CHECK (rating BETWEEN 1 AND 5),
    ease_label VARCHAR(40),
    comment TEXT,
    created_by INTEGER REFERENCES staff_users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_feedback_session ON feedback(session_id);

CREATE TABLE IF NOT EXISTS audit_logs (
    id BIGSERIAL PRIMARY KEY,
    actor_user_id INTEGER REFERENCES staff_users(id) ON DELETE SET NULL,
    actor_role VARCHAR(32) NOT NULL,
    action VARCHAR(80) NOT NULL,
    target_type VARCHAR(64) NOT NULL,
    target_id VARCHAR(64),
    details JSONB NOT NULL DEFAULT '{}'::jsonb,
    ip_address VARCHAR(64),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_audit_logs_created_at ON audit_logs(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_audit_logs_action ON audit_logs(action);

CREATE TABLE IF NOT EXISTS system_labels (
    id SERIAL PRIMARY KEY,
    label_key VARCHAR(100) NOT NULL UNIQUE,
    category VARCHAR(64) NOT NULL DEFAULT 'ui',
    text_fil TEXT NOT NULL,
    text_en TEXT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
