"""PostgreSQL connection pooling and idempotent schema/seed initialization."""

from contextlib import contextmanager
from queue import Empty, Full, LifoQueue
import threading
from typing import Generator

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.config import Settings, get_settings


class Row:
    """Lightweight attribute- and key-accessible view over one database row."""

    def __init__(self, data: dict | None = None, **extra):
        self.__dict__.update(data or {})
        self.__dict__.update(extra)

    def __getitem__(self, key: str):
        return self.__dict__[key]

    def get(self, key: str, default=None):
        return self.__dict__.get(key, default)


def normalize_dsn(database_url: str) -> str:
    """Turn a driver-suffixed URL into a libpq DSN understood by psycopg."""
    for prefix in ("postgresql+psycopg://", "postgresql+psycopg2://", "postgres://"):
        if database_url.startswith(prefix):
            return "postgresql://" + database_url[len(prefix):]
    return database_url


def fetch_all(conn: psycopg.Connection, sql: str, params=None) -> list[Row]:
    """Run a query and return every row wrapped in :class:`Row`."""
    return [Row(r) for r in conn.execute(sql, params).fetchall()]


def fetch_one(conn: psycopg.Connection, sql: str, params=None) -> Row | None:
    """Run a query and return the first row (or ``None``) wrapped in :class:`Row`."""
    row = conn.execute(sql, params).fetchone()
    return Row(row) if row else None


def fetch_scalar(conn: psycopg.Connection, sql: str, params=None):
    """Run a single-column query and return the scalar value (or ``None``)."""
    row = conn.execute(sql, params).fetchone()
    return next(iter(row.values())) if row else None


def insert_returning_id(conn: psycopg.Connection, sql: str, params=None) -> int:
    """Run an ``INSERT ... RETURNING id`` and return the new primary key."""
    return fetch_scalar(conn, sql, params)


def load_session_bundle(conn: psycopg.Connection, reference_code: str) -> Row | None:
    """Load a request session with its template, fields, answers, and related rows."""
    session = fetch_one(
        conn, "SELECT * FROM request_sessions WHERE reference_code = %s", (reference_code.strip(),)
    )
    if not session:
        return None
    template = fetch_one(conn, "SELECT * FROM form_templates WHERE id = %s", (session.template_id,))
    if template:
        template.document_type = fetch_one(
            conn, "SELECT * FROM document_types WHERE id = %s", (template.document_type_id,)
        )
        template.fields = fetch_all(
            conn,
            "SELECT * FROM form_fields WHERE template_id = %s ORDER BY sort_order, id",
            (template.id,),
        )
    session.template = template
    session.answers = fetch_all(
        conn, "SELECT * FROM form_answers WHERE session_id = %s ORDER BY id", (session.id,)
    )
    session.turns = fetch_all(
        conn,
        "SELECT * FROM conversation_turns WHERE session_id = %s ORDER BY turn_number, id",
        (session.id,),
    )
    session.validation_flags = fetch_all(
        conn, "SELECT * FROM validation_flags WHERE session_id = %s ORDER BY id", (session.id,)
    )
    session.feedback_entries = fetch_all(
        conn, "SELECT * FROM feedback WHERE session_id = %s ORDER BY id", (session.id,)
    )
    session.generated_document = fetch_one(
        conn, "SELECT * FROM generated_documents WHERE session_id = %s", (session.id,)
    )
    session.reviewer = (
        fetch_one(conn, "SELECT id, full_name FROM staff_users WHERE id = %s", (session.reviewed_by,))
        if session.reviewed_by
        else None
    )
    return session


class ConnectionPool:
    """Small thread-safe pool of psycopg connections."""

    def __init__(self, database_url: str, max_size: int = 10, **connect_kwargs):
        self._dsn = normalize_dsn(database_url)
        self._connect_kwargs = connect_kwargs
        self._max_size = max_size
        self._idle: LifoQueue = LifoQueue(maxsize=max_size)
        self._lock = threading.Lock()
        self._size = 0

    def _new_connection(self) -> psycopg.Connection:
        return psycopg.connect(self._dsn, row_factory=dict_row, **self._connect_kwargs)

    def acquire(self) -> psycopg.Connection:
        try:
            conn = self._idle.get_nowait()
        except Empty:
            with self._lock:
                if self._size < self._max_size:
                    self._size += 1
                    return self._new_connection()
            conn = self._idle.get()
        if conn.closed:
            with self._lock:
                self._size -= 1
            return self.acquire()
        return conn

    def release(self, conn: psycopg.Connection) -> None:
        if conn.closed:
            with self._lock:
                self._size -= 1
            return
        try:
            conn.rollback()
        except psycopg.Error:
            conn.close()
            with self._lock:
                self._size -= 1
            return
        try:
            self._idle.put_nowait(conn)
        except Full:
            conn.close()
            with self._lock:
                self._size -= 1

    def close_all(self) -> None:
        while True:
            try:
                conn = self._idle.get_nowait()
            except Empty:
                break
            conn.close()
            with self._lock:
                self._size -= 1


_settings = get_settings()
pool = ConnectionPool(
    _settings.database_url,
    max_size=10,
    connect_timeout=5,
    options=f"-csearch_path={_settings.db_schema},{_settings.audit_schema},public",
)


@contextmanager
def get_conn(conn_pool: "ConnectionPool | None" = None) -> Generator[psycopg.Connection, None, None]:
    """Yield a pooled connection and always return it to the pool."""
    source = conn_pool or pool
    conn = source.acquire()
    try:
        yield conn
    finally:
        source.release(conn)


def get_db() -> Generator[psycopg.Connection, None, None]:
    """FastAPI dependency that yields a pooled PostgreSQL connection."""
    with get_conn() as conn:
        yield conn


DEFAULT_LABELS = [
    ("welcome_heading", "welcome", "Magandang araw po! Maligayang pagdating sa GabAI.", "Good day! Welcome to GabAI."),
    ("welcome_body", "welcome", "Handa po kaming tulungan kayong sagutan ang inyong request form. Sasamahan namin kayo sa bawat hakbang.", "We are ready to help you complete your request form. We will guide you one step at a time."),
    ("welcome_sub", "welcome", "Madali lang po ito. Isang tanong lamang sa bawat hakbang.", "This is easy. Only one question at each step."),
    ("btn_start", "welcome", "SIMULAN", "START"),
    ("btn_continue", "navigation", "KUMPIRMAHIN AT MAGPATULOY", "CONFIRM AND CONTINUE"),
    ("btn_back", "navigation", "BUMALIK", "GO BACK"),
    ("btn_repeat", "voice", "ULITIN ANG TANONG", "REPEAT QUESTION"),
    ("voice_ready", "voice", "Handa na po akong makinig.", "I am ready to listen."),
    ("voice_listening", "voice", "Nakikinig po ako. Maaari na kayong magsalita.", "I am listening. You may speak now."),
    ("voice_processing", "voice", "Sandali lamang po. Pinoproseso ang inyong sagot.", "Just a moment. Processing your answer."),
    ("voice_success", "voice", "Ito po ang aking narinig. Tama po ba?", "Here is what I heard. Is this correct?"),
    ("voice_error", "voice", "Pasensya na po, hindi ko naintindihan. Maaari po ba ninyong ulitin?", "Sorry, I did not understand. Could you please repeat?"),
    ("review_instruction", "review", "Pakisuri po ang inyong mga sagot bago gumawa ng request form.", "Please review your answers before generating your request form."),
    ("pdf_success", "pdf", "Matagumpay na nagawa ang inyong request form!", "Your request form has been generated successfully!"),
    ("pdf_reminder", "pdf", "Dalhin po ang inyong printed form sa City Civil Registrar's Office para sa pagsusuri at beripikasyon ng staff.", "Please bring your printed form to the City Civil Registrar's Office for staff review and verification."),
]


def _sample_fields_for_code(code: str) -> list[dict]:
    """Return clearly marked sample configurable fields for Form 1A, 2A, and 3A."""
    common_requester = {
        "field_key": "requester_full_name",
        "label_fil": "Buong Pangalan ng Humihiling",
        "label_en": "Full Name of Requester",
        "question_fil": "ANO PO ANG INYONG BUONG PANGALAN BILANG HUMIHILING?",
        "question_en": "WHAT IS YOUR FULL NAME AS THE REQUESTER?",
        "hint_fil": "Sabihin o i-type ang Pangalan, Gitnang Pangalan, at Apelyido (hal. Maria Santos Reyes).",
        "hint_en": "Speak or type First Name, Middle Name, and Last Name.",
        "field_type": "text",
        "is_required": True,
        "requires_confirmation": True,
        "validation_rules": {"min_length": 3, "max_length": 150, "name_format": True},
    }
    common_relationship = {
        "field_key": "relationship_to_owner",
        "label_fil": "Relasyon sa May-ari ng Dokumento",
        "label_en": "Relationship to Document Owner",
        "question_fil": "ANO PO ANG INYONG RELASYON SA MAY-ARI NG DOKUMENTO?",
        "question_en": "WHAT IS YOUR RELATIONSHIP TO THE DOCUMENT OWNER?",
        "hint_fil": "Pumili o sabihin kung Sarili, Asawa, Anak, Magulang, o Kinatawan.",
        "hint_en": "Choose or say Self, Spouse, Child, Parent, or Representative.",
        "field_type": "select",
        "is_required": True,
        "requires_confirmation": False,
        "validation_rules": {
            "choices": [
                {"value": "Sarili (Self)", "label_fil": "Sarili", "label_en": "Self"},
                {"value": "Asawa (Spouse)", "label_fil": "Asawa", "label_en": "Spouse"},
                {"value": "Anak (Child)", "label_fil": "Anak", "label_en": "Child"},
                {"value": "Magulang (Parent)", "label_fil": "Magulang", "label_en": "Parent"},
                {"value": "Kinatawan (Authorized Representative)", "label_fil": "Awtorisadong Kinatawan", "label_en": "Authorized Representative"},
            ]
        },
    }
    common_purpose = {
        "field_key": "purpose",
        "label_fil": "Layunin ng Pagkuha",
        "label_en": "Purpose of Request",
        "question_fil": "ANO PO ANG LAYUNIN O DAHILAN NG PAGKUHA NG KOPYA?",
        "question_en": "WHAT IS THE PURPOSE OF REQUESTING THIS COPY?",
        "hint_fil": "Halimbawa: Senior Citizen ID, SSS/GSIS, PhilHealth, Pasaporte, o Personal na Rekord.",
        "hint_en": "Example: Senior Citizen ID, SSS/GSIS, PhilHealth, Passport, or Personal Record.",
        "field_type": "select",
        "is_required": True,
        "requires_confirmation": False,
        "validation_rules": {
            "choices": [
                {"value": "Senior Citizen ID / Benefits", "label_fil": "Senior Citizen ID / Benepisyo", "label_en": "Senior Citizen ID / Benefits"},
                {"value": "SSS / GSIS / Pension", "label_fil": "SSS / GSIS / Pensyon", "label_en": "SSS / GSIS / Pension"},
                {"value": "PhilHealth / Medical", "label_fil": "PhilHealth / Medikal", "label_en": "PhilHealth / Medical"},
                {"value": "Passport / Travel", "label_fil": "Pasaporte / Paglalakbay", "label_en": "Passport / Travel"},
                {"value": "Legal / Personal Record", "label_fil": "Legal / Personal na Rekord", "label_en": "Legal / Personal Record"},
            ]
        },
    }
    common_copies = {
        "field_key": "copies_requested",
        "label_fil": "Bilang ng Kopya",
        "label_en": "Number of Copies",
        "question_fil": "ILANG KOPYA PO ANG INYONG HIHILINGIN?",
        "question_en": "HOW MANY COPIES WOULD YOU LIKE TO REQUEST?",
        "hint_fil": "Maglagay ng bilang mula 1 hanggang 10 (hal. 1 o 2).",
        "hint_en": "Enter a number from 1 to 10.",
        "field_type": "number",
        "is_required": True,
        "requires_confirmation": False,
        "validation_rules": {"min_value": 1, "max_value": 10},
    }
    common_contact = {
        "field_key": "contact_number",
        "label_fil": "Numero ng Telepono (Opsyonal)",
        "label_en": "Contact Number (Optional)",
        "question_fil": "ANO PO ANG INYONG CONTACT NUMBER KUNG MAYROON? MAAARI PO ITONG LAKTAWAN KUNG WALA.",
        "question_en": "WHAT IS YOUR CONTACT NUMBER, IF AVAILABLE? YOU MAY SKIP THIS IF NONE.",
        "hint_fil": "Halimbawa: 09171234567. Kung wala, pindutin ang Laktawan o sabihing \"laktawan\".",
        "hint_en": "Example: 09171234567. If none, press Skip or say \"skip\".",
        "field_type": "phone",
        "is_required": False,
        "requires_confirmation": False,
        "validation_rules": {"phone_ph": True},
    }
    common_address = {
        "field_key": "requester_address",
        "label_fil": "Kasalukuyang Tirahan",
        "label_en": "Current Address",
        "question_fil": "ANO PO ANG INYONG KASALUKUYANG TIRAHAN?",
        "question_en": "WHAT IS YOUR CURRENT HOME ADDRESS?",
        "hint_fil": "Ilagay ang Barangay, Lungsod o Bayan, at Lalawigan na pinaghihiwalay ng kuwit (hal. Brgy. Poblacion I, Santo Tomas City, Batangas).",
        "hint_en": "Include Barangay, City/Municipality, and Province separated by commas (e.g., Brgy. Poblacion I, Santo Tomas City, Batangas).",
        "field_type": "address",
        "is_required": True,
        "requires_confirmation": True,
        "validation_rules": {"min_length": 5, "max_length": 250, "require_full_address": True},
    }

    if code == "FORM_1A":
        specific = [
            common_requester,
            common_relationship,
            {
                "field_key": "document_owner_name",
                "label_fil": "Pangalan ng May-ari ng Birth Certificate",
                "label_en": "Full Name on Birth Record",
                "question_fil": "ANO PO ANG BUONG PANGALAN NG TAONG NAKASAAD SA BIRTH CERTIFICATE?",
                "question_en": "WHAT IS THE FULL NAME OF THE PERSON ON THE BIRTH CERTIFICATE?",
                "hint_fil": "Pangalan, Gitnang Pangalan, at Apelyido noong ipinanganak.",
                "hint_en": "First, Middle, and Last Name at birth.",
                "field_type": "text",
                "is_required": True,
                "requires_confirmation": True,
                "validation_rules": {"min_length": 3, "max_length": 150, "name_format": True},
            },
            {
                "field_key": "birth_date",
                "label_fil": "Petsa ng Kapanganakan",
                "label_en": "Date of Birth",
                "question_fil": "KAILAN PO ANG PETSA NG KAPANGANAKAN?",
                "question_en": "WHAT IS THE DATE OF BIRTH?",
                "hint_fil": "Halimbawa: 1958-05-14 o Mayo 14, 1958.",
                "hint_en": "Example: 1958-05-14 or May 14, 1958.",
                "field_type": "date",
                "is_required": True,
                "requires_confirmation": True,
                "validation_rules": {"no_future_date": True, "min_year": 1900},
            },
            {
                "field_key": "birth_place",
                "label_fil": "Lugar ng Kapanganakan",
                "label_en": "Place of Birth",
                "question_fil": "SAAN PO IPINANGANAK? (LUNGSOD O BAYAN AT LALAWIGAN)",
                "question_en": "WHERE WAS THE PERSON BORN? (CITY/MUNICIPALITY AND PROVINCE)",
                "hint_fil": "Ilagay ang Lungsod/Bayan at Lalawigan na pinaghihiwalay ng kuwit (hal. Santo Tomas, Batangas).",
                "hint_en": "Include City/Municipality and Province separated by a comma (e.g., Santo Tomas, Batangas).",
                "field_type": "address",
                "is_required": True,
                "requires_confirmation": True,
                "validation_rules": {"min_length": 3, "max_length": 200, "require_city_province": True},
            },
            {
                "field_key": "mother_maiden_name",
                "label_fil": "Buong Pangalan ng Ina (Noong Dalaga)",
                "label_en": "Mother's Full Maiden Name",
                "question_fil": "ANO PO ANG BUONG PANGALAN NG INA NOONG SIYA AY DALAGA PA?",
                "question_en": "WHAT IS THE MOTHER'S FULL MAIDEN NAME?",
                "hint_fil": "Pangalan at Apelyido ng ina bago ikasal.",
                "hint_en": "Mother's first, middle, and maiden surname.",
                "field_type": "text",
                "is_required": True,
                "requires_confirmation": True,
                "validation_rules": {"min_length": 3, "max_length": 150, "name_format": True},
            },
            {
                "field_key": "father_full_name",
                "label_fil": "Buong Pangalan ng Ama",
                "label_en": "Father's Full Name",
                "question_fil": "ANO PO ANG BUONG PANGALAN NG AMA?",
                "question_en": "WHAT IS THE FATHER'S FULL NAME?",
                "hint_fil": "Maaaring ilagay ang 'Hindi Nakasaad' kung walang pangalan ng ama sa rekord.",
                "hint_en": "Enter father's full name or 'Not Applicable' if not listed.",
                "field_type": "text",
                "is_required": True,
                "requires_confirmation": True,
                "validation_rules": {"min_length": 2, "max_length": 150},
            },
            common_address,
            common_purpose,
            common_copies,
            common_contact,
        ]
    elif code == "FORM_2A":
        specific = [
            common_requester,
            common_relationship,
            {
                "field_key": "deceased_full_name",
                "label_fil": "Buong Pangalan ng Yumao",
                "label_en": "Full Name of Deceased",
                "question_fil": "ANO PO ANG BUONG PANGALAN NG TAONG YUMAO?",
                "question_en": "WHAT IS THE FULL NAME OF THE DECEASED PERSON?",
                "hint_fil": "Pangalan, Gitnang Pangalan, at Apelyido.",
                "hint_en": "First, Middle, and Last Name.",
                "field_type": "text",
                "is_required": True,
                "requires_confirmation": True,
                "validation_rules": {"min_length": 3, "max_length": 150, "name_format": True},
            },
            {
                "field_key": "death_date",
                "label_fil": "Petsa ng Pagkamatay",
                "label_en": "Date of Death",
                "question_fil": "KAILAN PO ANG PETSA NG PAGKAMATAY?",
                "question_en": "WHAT IS THE DATE OF DEATH?",
                "hint_fil": "Halimbawa: 2021-11-02 o Nobyembre 2, 2021.",
                "hint_en": "Example: 2021-11-02 or November 2, 2021.",
                "field_type": "date",
                "is_required": True,
                "requires_confirmation": True,
                "validation_rules": {"no_future_date": True, "min_year": 1900},
            },
            {
                "field_key": "death_place",
                "label_fil": "Lugar ng Pagkamatay",
                "label_en": "Place of Death",
                "question_fil": "SAAN PO PUMANAW? (LUNGSOD O BAYAN AT LALAWIGAN)",
                "question_en": "WHERE DID THE DEATH OCCUR? (CITY/MUNICIPALITY AND PROVINCE)",
                "hint_fil": "Ilagay ang Lungsod/Bayan at Lalawigan (hal. Santo Tomas City, Batangas).",
                "hint_en": "Include City/Municipality and Province (e.g., Santo Tomas City, Batangas).",
                "field_type": "address",
                "is_required": True,
                "requires_confirmation": True,
                "validation_rules": {"min_length": 3, "max_length": 200, "require_city_province": True},
            },
            common_address,
            common_purpose,
            common_copies,
            common_contact,
        ]
    else:
        specific = [
            common_requester,
            common_relationship,
            {
                "field_key": "husband_full_name",
                "label_fil": "Buong Pangalan ng Lalaking Asawa (Husband)",
                "label_en": "Husband's Full Name",
                "question_fil": "ANO PO ANG BUONG PANGALAN NG LALAKING ASAWA?",
                "question_en": "WHAT IS THE HUSBAND'S FULL NAME?",
                "hint_fil": "Pangalan, Gitnang Pangalan, at Apelyido.",
                "hint_en": "First, Middle, and Last Name.",
                "field_type": "text",
                "is_required": True,
                "requires_confirmation": True,
                "validation_rules": {"min_length": 3, "max_length": 150, "name_format": True},
            },
            {
                "field_key": "wife_maiden_name",
                "label_fil": "Buong Pangalan ng Babaeng Asawa (Noong Dalaga)",
                "label_en": "Wife's Full Maiden Name",
                "question_fil": "ANO PO ANG BUONG PANGALAN NG BABAENG ASAWA NOONG SIYA AY DALAGA PA?",
                "question_en": "WHAT IS THE WIFE'S FULL MAIDEN NAME?",
                "hint_fil": "Pangalan at Apelyido noong dalaga bago ikasal.",
                "hint_en": "Wife's full name before marriage.",
                "field_type": "text",
                "is_required": True,
                "requires_confirmation": True,
                "validation_rules": {"min_length": 3, "max_length": 150, "name_format": True},
            },
            {
                "field_key": "marriage_date",
                "label_fil": "Petsa ng Kasal",
                "label_en": "Date of Marriage",
                "question_fil": "KAILAN PO ANG PETSA NG KASAL?",
                "question_en": "WHAT IS THE DATE OF MARRIAGE?",
                "hint_fil": "Halimbawa: 1988-06-18 o Hunyo 18, 1988.",
                "hint_en": "Example: 1988-06-18 or June 18, 1988.",
                "field_type": "date",
                "is_required": True,
                "requires_confirmation": True,
                "validation_rules": {"no_future_date": True, "min_year": 1900},
            },
            {
                "field_key": "marriage_place",
                "label_fil": "Lugar ng Kasal",
                "label_en": "Place of Marriage",
                "question_fil": "SAAN PO IKINASAL? (LUNGSOD O BAYAN AT LALAWIGAN)",
                "question_en": "WHERE DID THE MARRIAGE TAKE PLACE?",
                "hint_fil": "Ilagay ang Lungsod/Bayan at Lalawigan (hal. Santo Tomas, Batangas).",
                "hint_en": "Include City/Municipality and Province (e.g., Santo Tomas, Batangas).",
                "field_type": "address",
                "is_required": True,
                "requires_confirmation": True,
                "validation_rules": {"min_length": 3, "max_length": 200, "require_city_province": True},
            },
            common_address,
            common_purpose,
            common_copies,
            common_contact,
        ]

    start_y = 605
    step_y = 44
    for idx, field in enumerate(specific, start=1):
        field["sort_order"] = idx
        field["pdf_layout"] = {
            "page": 1,
            "label_x": 54,
            "x": 235,
            "y": max(90, start_y - (idx - 1) * step_y),
            "width": 325,
            "font_size": 10.5,
            "align": "left",
        }
    return specific


APP_DDL = """
CREATE TABLE IF NOT EXISTS roles (
    id SERIAL PRIMARY KEY,
    name VARCHAR(32) NOT NULL UNIQUE,
    description VARCHAR(255) NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL
);

CREATE TABLE IF NOT EXISTS staff_users (
    id SERIAL PRIMARY KEY,
    username VARCHAR(64) NOT NULL UNIQUE,
    full_name VARCHAR(150) NOT NULL,
    email VARCHAR(150) UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    role_id INTEGER NOT NULL REFERENCES roles (id) ON DELETE RESTRICT,
    is_active BOOLEAN NOT NULL DEFAULT true,
    last_login_at TIMESTAMP WITH TIME ZONE,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_staff_users_role_id ON staff_users (role_id);

CREATE TABLE IF NOT EXISTS document_types (
    id SERIAL PRIMARY KEY,
    code VARCHAR(32) NOT NULL UNIQUE,
    name_fil VARCHAR(150) NOT NULL,
    name_en VARCHAR(150) NOT NULL,
    description_fil TEXT NOT NULL,
    description_en TEXT NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT true,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL
);

CREATE TABLE IF NOT EXISTS document_requirements (
    id SERIAL PRIMARY KEY,
    document_type_id INTEGER NOT NULL REFERENCES document_types (id) ON DELETE CASCADE,
    title_fil VARCHAR(200) NOT NULL,
    title_en VARCHAR(200) NOT NULL,
    details_fil TEXT NOT NULL,
    details_en TEXT NOT NULL,
    is_placeholder BOOLEAN NOT NULL DEFAULT true,
    sort_order INTEGER NOT NULL DEFAULT 1,
    is_active BOOLEAN NOT NULL DEFAULT true,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_doc_requirements_type ON document_requirements (document_type_id, sort_order);

CREATE TABLE IF NOT EXISTS form_templates (
    id SERIAL PRIMARY KEY,
    document_type_id INTEGER NOT NULL REFERENCES document_types (id) ON DELETE RESTRICT,
    name VARCHAR(200) NOT NULL,
    version VARCHAR(32) NOT NULL DEFAULT '1.0-sample',
    paper_size VARCHAR(16) NOT NULL DEFAULT 'LETTER',
    official_pdf_path VARCHAR(500),
    is_sample_template BOOLEAN NOT NULL DEFAULT true,
    is_active BOOLEAN NOT NULL DEFAULT true,
    created_by INTEGER REFERENCES staff_users (id) ON DELETE SET NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_form_templates_doc_type ON form_templates (document_type_id, is_active);
CREATE INDEX IF NOT EXISTS idx_form_templates_created_by ON form_templates (created_by);

CREATE TABLE IF NOT EXISTS form_fields (
    id SERIAL PRIMARY KEY,
    template_id INTEGER NOT NULL REFERENCES form_templates (id) ON DELETE CASCADE,
    field_key VARCHAR(80) NOT NULL,
    label_fil VARCHAR(200) NOT NULL,
    label_en VARCHAR(200) NOT NULL,
    question_fil TEXT NOT NULL,
    question_en TEXT NOT NULL,
    hint_fil TEXT NOT NULL DEFAULT '',
    hint_en TEXT NOT NULL DEFAULT '',
    field_type VARCHAR(32) NOT NULL,
    is_required BOOLEAN NOT NULL DEFAULT true,
    requires_confirmation BOOLEAN NOT NULL DEFAULT true,
    validation_rules JSONB NOT NULL DEFAULT '{}'::jsonb,
    pdf_layout JSONB NOT NULL DEFAULT '{}'::jsonb,
    sort_order INTEGER NOT NULL DEFAULT 1,
    is_active BOOLEAN NOT NULL DEFAULT true,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
    CONSTRAINT uq_template_field_key UNIQUE (template_id, field_key)
);
CREATE INDEX IF NOT EXISTS idx_form_fields_template_order ON form_fields (template_id, sort_order);

CREATE TABLE IF NOT EXISTS request_sessions (
    id SERIAL PRIMARY KEY,
    reference_code VARCHAR(32) NOT NULL UNIQUE,
    template_id INTEGER NOT NULL REFERENCES form_templates (id) ON DELETE RESTRICT,
    language VARCHAR(8) NOT NULL DEFAULT 'fil',
    input_mode VARCHAR(16) NOT NULL DEFAULT 'voice',
    status VARCHAR(32) NOT NULL DEFAULT 'in_progress',
    review_status VARCHAR(32) NOT NULL DEFAULT 'pending_review',
    staff_notes TEXT,
    reviewed_by INTEGER REFERENCES staff_users (id) ON DELETE SET NULL,
    reviewed_at TIMESTAMP WITH TIME ZONE,
    expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
    purged_at TIMESTAMP WITH TIME ZONE,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_request_sessions_status ON request_sessions (status, review_status);
CREATE INDEX IF NOT EXISTS idx_request_sessions_expires_at ON request_sessions (expires_at);
CREATE INDEX IF NOT EXISTS idx_request_sessions_template_id ON request_sessions (template_id);
CREATE INDEX IF NOT EXISTS idx_request_sessions_reviewed_by ON request_sessions (reviewed_by);

CREATE TABLE IF NOT EXISTS conversation_turns (
    id SERIAL PRIMARY KEY,
    session_id INTEGER NOT NULL REFERENCES request_sessions (id) ON DELETE CASCADE,
    field_id INTEGER REFERENCES form_fields (id) ON DELETE SET NULL,
    turn_number INTEGER NOT NULL,
    input_mode VARCHAR(16) NOT NULL,
    prompt_text TEXT NOT NULL,
    raw_transcript TEXT,
    had_validation_error BOOLEAN NOT NULL DEFAULT false,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_conv_turns_session ON conversation_turns (session_id, turn_number);
CREATE INDEX IF NOT EXISTS idx_conv_turns_field_id ON conversation_turns (field_id);

CREATE TABLE IF NOT EXISTS form_answers (
    id SERIAL PRIMARY KEY,
    session_id INTEGER NOT NULL REFERENCES request_sessions (id) ON DELETE CASCADE,
    field_id INTEGER NOT NULL REFERENCES form_fields (id) ON DELETE CASCADE,
    answer_value TEXT NOT NULL,
    normalized_value TEXT,
    is_confirmed BOOLEAN NOT NULL DEFAULT false,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
    CONSTRAINT uq_session_field_answer UNIQUE (session_id, field_id)
);
CREATE INDEX IF NOT EXISTS idx_form_answers_session ON form_answers (session_id);
CREATE INDEX IF NOT EXISTS idx_form_answers_field_id ON form_answers (field_id);

CREATE TABLE IF NOT EXISTS validation_flags (
    id SERIAL PRIMARY KEY,
    session_id INTEGER NOT NULL REFERENCES request_sessions (id) ON DELETE CASCADE,
    field_id INTEGER REFERENCES form_fields (id) ON DELETE SET NULL,
    rule_code VARCHAR(64) NOT NULL,
    severity VARCHAR(16) NOT NULL DEFAULT 'error',
    message_fil TEXT NOT NULL,
    message_en TEXT NOT NULL,
    resolved BOOLEAN NOT NULL DEFAULT false,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_validation_flags_session ON validation_flags (session_id, resolved);
CREATE INDEX IF NOT EXISTS idx_validation_flags_field_id ON validation_flags (field_id);

CREATE TABLE IF NOT EXISTS generated_documents (
    id SERIAL PRIMARY KEY,
    session_id INTEGER NOT NULL UNIQUE REFERENCES request_sessions (id) ON DELETE CASCADE,
    template_id INTEGER NOT NULL REFERENCES form_templates (id) ON DELETE RESTRICT,
    file_name VARCHAR(255) NOT NULL,
    file_path VARCHAR(500),
    sha256_hash VARCHAR(64) NOT NULL,
    is_sample_output BOOLEAN NOT NULL DEFAULT true,
    generated_at TIMESTAMP WITH TIME ZONE NOT NULL,
    purged_at TIMESTAMP WITH TIME ZONE
);
CREATE INDEX IF NOT EXISTS idx_generated_documents_template_id ON generated_documents (template_id);

CREATE TABLE IF NOT EXISTS feedback (
    id SERIAL PRIMARY KEY,
    session_id INTEGER NOT NULL REFERENCES request_sessions (id) ON DELETE CASCADE,
    source_role VARCHAR(16) NOT NULL,
    rating SMALLINT,
    ease_label VARCHAR(40),
    comment TEXT,
    created_by INTEGER REFERENCES staff_users (id) ON DELETE SET NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    CONSTRAINT ck_rating_range CHECK (rating IS NULL OR (rating >= 1 AND rating <= 5))
);
CREATE INDEX IF NOT EXISTS idx_feedback_session ON feedback (session_id);
CREATE INDEX IF NOT EXISTS idx_feedback_created_by ON feedback (created_by);

CREATE TABLE IF NOT EXISTS system_labels (
    id SERIAL PRIMARY KEY,
    label_key VARCHAR(100) NOT NULL UNIQUE,
    category VARCHAR(64) NOT NULL DEFAULT 'ui',
    text_fil TEXT NOT NULL,
    text_en TEXT NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL
);
"""

AUDIT_DDL = """
CREATE TABLE IF NOT EXISTS __AUDIT_SCHEMA__.audit_log (
    audit_id SERIAL PRIMARY KEY,
    action VARCHAR(40) NOT NULL,
    entity_name VARCHAR(60) NOT NULL,
    entity_id VARCHAR(100),
    occurred_at TIMESTAMP WITH TIME ZONE NOT NULL,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb
);
"""


def _ensure_schema(conn: psycopg.Connection, schema_name: str) -> None:
    """Create a schema if missing (safe to run repeatedly)."""
    if not schema_name.isidentifier():
        return
    conn.execute(f'CREATE SCHEMA IF NOT EXISTS "{schema_name}"')
    conn.commit()


def init_and_seed_db(settings: Settings | None = None) -> None:
    """Create tables if missing and insert idempotent initial seed data."""
    from app.security import hash_password

    cfg = settings or get_settings()
    conn = psycopg.connect(
        normalize_dsn(cfg.database_url),
        row_factory=dict_row,
        connect_timeout=5,
        options=f"-csearch_path={cfg.db_schema},{cfg.audit_schema},public",
    )
    try:
        _ensure_schema(conn, cfg.db_schema)
        _ensure_schema(conn, cfg.audit_schema)
        conn.execute(APP_DDL)
        conn.execute(AUDIT_DDL.replace("__AUDIT_SCHEMA__", cfg.audit_schema))

        roles_map: dict[str, int] = {}
        for role_name, desc in [
            ("staff", "City Civil Registrar Office Staff - Reviews generated forms and provides verification feedback"),
            ("admin", "System Administrator - Manages staff accounts, form templates, requirements, rules, and reports"),
        ]:
            role = fetch_one(conn, "SELECT id FROM roles WHERE name = %s", (role_name,))
            if role:
                roles_map[role_name] = role.id
            else:
                roles_map[role_name] = insert_returning_id(
                    conn,
                    "INSERT INTO roles (name, description, created_at) VALUES (%s, %s, now()) RETURNING id",
                    (role_name, desc),
                )

        for username, full_name, email, pw, role_name in [
            (cfg.seed_admin_username, "CCRO System Administrator", "admin@santotomas-ccro.local", cfg.seed_admin_password, "admin"),
            (cfg.seed_staff_username, "CCRO Frontline Staff", "staff1@santotomas-ccro.local", cfg.seed_staff_password, "staff"),
        ]:
            existing_user = fetch_one(conn, "SELECT id FROM staff_users WHERE username = %s", (username,))
            if not existing_user:
                conn.execute(
                    """
                    INSERT INTO staff_users
                        (username, full_name, email, password_hash, role_id, is_active, created_at, updated_at)
                    VALUES (%s, %s, %s, %s, %s, true, now(), now())
                    """,
                    (username, full_name, email, hash_password(pw), roles_map[role_name]),
                )

        doc_defs = [
            (
                "FORM_1A",
                "Form 1A — Sertipiko ng Kapanganakan",
                "Form 1A — Certificate of Live Birth",
                "Para sa paghiling ng sertipikadong kopya ng rekord ng kapanganakan.",
                "For requesting a certified copy of a birth record.",
                "Form 1A — Sample Request Template (Replace with Official CCRO Form)",
            ),
            (
                "FORM_2A",
                "Form 2A — Sertipiko ng Kamatayan",
                "Form 2A — Certificate of Death",
                "Para sa paghiling ng sertipikadong kopya ng rekord ng kamatayan.",
                "For requesting a certified copy of a death record.",
                "Form 2A — Sample Request Template (Replace with Official CCRO Form)",
            ),
            (
                "FORM_3A",
                "Form 3A — Sertipiko ng Kasal",
                "Form 3A — Certificate of Marriage",
                "Para sa paghiling ng sertipikadong kopya ng rekord ng kasal.",
                "For requesting a certified copy of a marriage record.",
                "Form 3A — Sample Request Template (Replace with Official CCRO Form)",
            ),
        ]

        for code, n_fil, n_en, d_fil, d_en, tpl_name in doc_defs:
            dt = fetch_one(conn, "SELECT id FROM document_types WHERE code = %s", (code,))
            if dt:
                doc_type_id = dt.id
            else:
                doc_type_id = insert_returning_id(
                    conn,
                    """
                    INSERT INTO document_types
                        (code, name_fil, name_en, description_fil, description_en, is_active, created_at)
                    VALUES (%s, %s, %s, %s, %s, true, now())
                    RETURNING id
                    """,
                    (code, n_fil, n_en, d_fil, d_en),
                )

            has_req = fetch_one(
                conn,
                "SELECT id FROM document_requirements WHERE document_type_id = %s LIMIT 1",
                (doc_type_id,),
            )
            if not has_req:
                reqs = [
                    (
                        "Wastong Government-Issued ID ng Humihiling",
                        "Valid Government-Issued ID of Requester",
                        "Magdala ng orihinal at photocopy ng valid ID (hal. Senior Citizen ID, PhilSys National ID, UMID, o Pasaporte).",
                        "Bring the original and photocopy of a valid ID (e.g., Senior Citizen ID, PhilSys National ID, UMID, or Passport).",
                        1,
                    ),
                    (
                        "Awtorisasyon kung hindi ang may-ari ng dokumento",
                        "Authorization Letter if requesting for another person",
                        "Kung kumukuha para sa ibang tao, magdala ng authorization letter at valid ID ng may-ari ng dokumento at ng kinatawan.",
                        "If requesting on behalf of another person, bring a signed authorization letter and valid IDs of both owner and representative.",
                        2,
                    ),
                    (
                        "Pagsusuri ng Staff at Opisyal na Bayarin sa Window",
                        "Staff Verification and Official Counter Fee",
                        "Ang form na gagawin sa GabAI ay ipapasa pa sa City Civil Registrar staff para sa manual verification at pagbabayad sa cashier kung kinakailangan.",
                        "The printed form generated by GabAI must still be presented to City Civil Registrar staff for manual verification and applicable counter fees.",
                        3,
                    ),
                ]
                for t_fil, t_en, det_fil, det_en, s_ord in reqs:
                    conn.execute(
                        """
                        INSERT INTO document_requirements
                            (document_type_id, title_fil, title_en, details_fil, details_en,
                             is_placeholder, sort_order, is_active, created_at, updated_at)
                        VALUES (%s, %s, %s, %s, %s, true, %s, true, now(), now())
                        """,
                        (doc_type_id, t_fil, t_en, det_fil, det_en, s_ord),
                    )

            has_tpl = fetch_one(
                conn,
                "SELECT id FROM form_templates WHERE document_type_id = %s LIMIT 1",
                (doc_type_id,),
            )
            if not has_tpl:
                tpl_id = insert_returning_id(
                    conn,
                    """
                    INSERT INTO form_templates
                        (document_type_id, name, version, paper_size, official_pdf_path,
                         is_sample_template, is_active, created_at, updated_at)
                    VALUES (%s, %s, '1.0-sample', 'LETTER', NULL, true, true, now(), now())
                    RETURNING id
                    """,
                    (doc_type_id, tpl_name),
                )
                for fld in _sample_fields_for_code(code):
                    conn.execute(
                        """
                        INSERT INTO form_fields
                            (template_id, field_key, label_fil, label_en, question_fil, question_en,
                             hint_fil, hint_en, field_type, is_required, requires_confirmation,
                             validation_rules, pdf_layout, sort_order, is_active, created_at, updated_at)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, true, now(), now())
                        """,
                        (
                            tpl_id,
                            fld["field_key"],
                            fld["label_fil"],
                            fld["label_en"],
                            fld["question_fil"],
                            fld["question_en"],
                            fld.get("hint_fil", ""),
                            fld.get("hint_en", ""),
                            fld["field_type"],
                            fld.get("is_required", True),
                            fld.get("requires_confirmation", True),
                            Jsonb(fld.get("validation_rules", {})),
                            Jsonb(fld.get("pdf_layout", {})),
                            fld.get("sort_order", 1),
                        ),
                    )

        for key, cat, t_fil, t_en in DEFAULT_LABELS:
            existing_lbl = fetch_one(conn, "SELECT id FROM system_labels WHERE label_key = %s", (key,))
            if not existing_lbl:
                conn.execute(
                    """
                    INSERT INTO system_labels (label_key, category, text_fil, text_en, updated_at)
                    VALUES (%s, %s, %s, %s, now())
                    """,
                    (key, cat, t_fil, t_en),
                )

        for fld in fetch_all(conn, "SELECT id, field_key, validation_rules FROM form_fields"):
            rules = dict(fld.validation_rules or {})
            changed = False
            if fld.field_key in ("birth_place", "death_place", "marriage_place") and "require_city_province" not in rules:
                rules["require_city_province"] = True
                changed = True
            elif fld.field_key == "requester_address" and "require_full_address" not in rules:
                rules["require_full_address"] = True
                changed = True
            if changed:
                conn.execute(
                    "UPDATE form_fields SET validation_rules = %s, updated_at = now() WHERE id = %s",
                    (Jsonb(rules), fld.id),
                )

        for req in fetch_all(
            conn, "SELECT id, title_fil, title_en, details_fil, details_en FROM document_requirements"
        ):
            updates: dict[str, str] = {}
            for attr in ("title_fil", "title_en", "details_fil", "details_en"):
                val = getattr(req, attr) or ""
                cleaned = (
                    val.replace("[SAMPLE PLACEHOLDER] ", "")
                    .replace(" [Paalala: Placeholder lamang — i-update ayon sa opisyal na listahan ng CCRO.]", "")
                    .replace(" [Note: Placeholder only — update per official CCRO checklist.]", "")
                    .replace(" [Placeholder — beripikahin sa CCRO staff.]", "")
                    .replace(" [Placeholder — verify with CCRO staff.]", "")
                    .strip()
                )
                if cleaned != val:
                    updates[attr] = cleaned
            if updates:
                set_clause = ", ".join(f"{col} = %s" for col in updates)
                conn.execute(
                    f"UPDATE document_requirements SET {set_clause}, updated_at = now() WHERE id = %s",
                    (*updates.values(), req.id),
                )

        conn.execute(
            """
            UPDATE form_fields
            SET is_required = false,
                question_fil = %s,
                question_en = %s,
                hint_fil = %s,
                hint_en = %s,
                updated_at = now()
            WHERE field_key = 'contact_number'
            """,
            (
                "ANO PO ANG INYONG CONTACT NUMBER KUNG MAYROON? MAAARI PO ITONG LAKTAWAN KUNG WALA.",
                "WHAT IS YOUR CONTACT NUMBER, IF AVAILABLE? YOU MAY SKIP THIS IF NONE.",
                "Halimbawa: 09171234567. Kung wala, pindutin ang Laktawan o sabihing \"laktawan\".",
                "Example: 09171234567. If none, press Skip or say \"skip\".",
            ),
        )

        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
