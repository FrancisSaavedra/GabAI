"""Database engine, session management, and idempotent schema/seed initialization."""

from typing import Generator

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings, get_settings
from app.models import (
    Base,
    DocumentRequirement,
    DocumentType,
    FormField,
    FormTemplate,
    Role,
    StaffUser,
    SystemLabel,
)


def create_db_engine(database_url: str):
    connect_args = {}
    if database_url.startswith("sqlite"):
        connect_args = {"check_same_thread": False}
    elif database_url.startswith("postgresql"):
        # Keep the DBA schema (gabai) intact. Unqualified application tables
        # are created/read in gabai_app first, with public as fallback.
        connect_args = {"connect_timeout": 5, "options": "-csearch_path=gabai_app"}
    return create_engine(database_url, pool_pre_ping=True, future=True, connect_args=connect_args)


_settings = get_settings()
engine = create_db_engine(_settings.database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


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
        "question_fil": "ANO PO ANG INYONG CONTACT NUMBER KUNG MAYROON?",
        "question_en": "WHAT IS YOUR CONTACT NUMBER, IF AVAILABLE?",
        "hint_fil": "Halimbawa: 09171234567. Maaaring laktawan kung wala.",
        "hint_en": "Example: 09171234567. You may leave blank if none.",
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
    else:  # FORM_3A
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

    # Assign deterministic PDF layout coordinates on LETTER (612 x 792 pt)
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


def init_and_seed_db(target_engine=None, settings: Settings | None = None) -> None:
    """Create tables if missing and insert idempotent initial seed data."""
    from app.security import hash_password

    eng = target_engine or engine
    cfg = settings or get_settings()
    Base.metadata.create_all(bind=eng)

    with Session(eng) as db:
        # 1. Roles
        roles_map: dict[str, Role] = {}
        for role_name, desc in [
            ("staff", "City Civil Registrar Office Staff - Reviews generated forms and provides verification feedback"),
            ("admin", "System Administrator - Manages staff accounts, form templates, requirements, rules, and reports"),
        ]:
            role = db.execute(select(Role).where(Role.name == role_name)).scalar_one_or_none()
            if not role:
                role = Role(name=role_name, description=desc)
                db.add(role)
                db.flush()
            roles_map[role_name] = role

        # 2. Initial Admin & Staff Accounts (only created if username does not exist)
        for username, full_name, email, pw, role_name in [
            (cfg.seed_admin_username, "CCRO System Administrator", "admin@santotomas-ccro.local", cfg.seed_admin_password, "admin"),
            (cfg.seed_staff_username, "CCRO Frontline Staff", "staff1@santotomas-ccro.local", cfg.seed_staff_password, "staff"),
        ]:
            existing_user = db.execute(select(StaffUser).where(StaffUser.username == username)).scalar_one_or_none()
            if not existing_user:
                db.add(
                    StaffUser(
                        username=username,
                        full_name=full_name,
                        email=email,
                        password_hash=hash_password(pw),
                        role_id=roles_map[role_name].id,
                        is_active=True,
                    )
                )

        # 3. Document Types, Placeholder Requirements & Sample Templates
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
            dt = db.execute(select(DocumentType).where(DocumentType.code == code)).scalar_one_or_none()
            if not dt:
                dt = DocumentType(
                    code=code,
                    name_fil=n_fil,
                    name_en=n_en,
                    description_fil=d_fil,
                    description_en=d_en,
                    is_active=True,
                )
                db.add(dt)
                db.flush()

            has_req = db.execute(
                select(DocumentRequirement).where(DocumentRequirement.document_type_id == dt.id)
            ).first()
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
                    db.add(
                        DocumentRequirement(
                            document_type_id=dt.id,
                            title_fil=t_fil,
                            title_en=t_en,
                            details_fil=det_fil,
                            details_en=det_en,
                            is_placeholder=True,
                            sort_order=s_ord,
                            is_active=True,
                        )
                    )

            has_tpl = db.execute(
                select(FormTemplate).where(FormTemplate.document_type_id == dt.id)
            ).first()
            if not has_tpl:
                tpl = FormTemplate(
                    document_type_id=dt.id,
                    name=tpl_name,
                    version="1.0-sample",
                    paper_size="LETTER",
                    official_pdf_path=None,
                    is_sample_template=True,
                    is_active=True,
                )
                db.add(tpl)
                db.flush()
                for fld in _sample_fields_for_code(code):
                    db.add(FormField(template_id=tpl.id, **fld))

        # 4. System Labels
        for key, cat, t_fil, t_en in DEFAULT_LABELS:
            existing_lbl = db.execute(select(SystemLabel).where(SystemLabel.label_key == key)).scalar_one_or_none()
            if not existing_lbl:
                db.add(SystemLabel(label_key=key, category=cat, text_fil=t_fil, text_en=t_en))

        # 5. Ensure address/place validation flags are present on existing seeded fields
        for fld in db.execute(select(FormField)).scalars().all():
            rules = dict(fld.validation_rules or {})
            if fld.field_key in ("birth_place", "death_place", "marriage_place") and "require_city_province" not in rules:
                rules["require_city_province"] = True
                fld.validation_rules = rules
            elif fld.field_key == "requester_address" and "require_full_address" not in rules:
                rules["require_full_address"] = True
                fld.validation_rules = rules

        # 6. Strip legacy inline [SAMPLE PLACEHOLDER] tags from existing requirement rows
        for req in db.execute(select(DocumentRequirement)).scalars().all():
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
                    setattr(req, attr, cleaned)

        db.commit()
