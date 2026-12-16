"""Application configuration loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parent.parent

_PRIMARY_TO_STANDBY_PORT = {5433: 5432}


def derive_standby_url(primary_url: str) -> str:
    """Best-effort standby (replica) URL from the primary connection string.

    Reuses the same host/credentials/database and only swaps the port. Returns an
    empty string when the primary port is not a known primary/standby pair, so the
    caller can treat the standby as "not configured" instead of guessing.
    """
    parts = urlsplit(primary_url)
    standby_port = _PRIMARY_TO_STANDBY_PORT.get(parts.port or -1)
    if not standby_port or not parts.hostname:
        return ""
    userinfo = ""
    if parts.username:
        userinfo = parts.username + (f":{parts.password}" if parts.password else "") + "@"
    netloc = f"{userinfo}{parts.hostname}:{standby_port}"
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


class Settings(BaseSettings):
    app_name: str = "GabAI - City Civil Registrar's Office, Santo Tomas City, Batangas"
    app_env: str = "development"
    debug: bool = False

    database_url: str = "postgresql+psycopg://postgres:postgres@localhost:5432/gabai_db"
    db_schema: str = "gabai_app"
    audit_schema: str = "gabai"

    db_standby_url: str = ""

    secret_key: str = "dev-only-change-this-secret-key-before-production-32chars"
    session_cookie_name: str = "gabai_session"
    session_max_age_seconds: int = 28800
    cookie_secure: bool = False

    cors_origins: str = ""

    retention_hours: int = 24

    template_storage_dir: str = "storage/templates"
    generated_storage_dir: str = "storage/generated"

    stt_provider: str = "none"
    stt_api_key: str = ""
    stt_model: str = "whisper-1"
    stt_language: str = "tl"

    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"

    llm_provider: str = "gemini"
    llm_api_key: str = ""
    llm_model: str = "gemini-2.5-flash"

    @property
    def active_ai_provider(self) -> str:
        if self.gemini_api_key.strip():
            return "gemini"
        if self.llm_provider.lower().strip() not in ("", "none") and self.llm_api_key.strip():
            return self.llm_provider.lower().strip()
        return "none"

    @property
    def active_ai_api_key(self) -> str:
        if self.gemini_api_key.strip():
            return self.gemini_api_key.strip()
        return self.llm_api_key.strip()

    @property
    def active_ai_model(self) -> str:
        if self.gemini_api_key.strip():
            return self.gemini_model.strip() or "gemini-2.5-flash"
        return self.llm_model.strip() or "gemini-2.5-flash"

    seed_admin_username: str = "admin"
    seed_admin_password: str = "ChangeMeAdmin!2026"
    seed_staff_username: str = "staff1"
    seed_staff_password: str = "ChangeMeStaff!2026"

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def cors_origins_list(self) -> list[str]:
        """Parse CORS_ORIGINS into a clean list of origin URLs."""
        return [o.strip().rstrip("/") for o in self.cors_origins.split(",") if o.strip()]

    @property
    def standby_database_url(self) -> str:
        """Configured standby URL, or one derived from the primary connection."""
        return self.db_standby_url.strip() or derive_standby_url(self.database_url)

    @property
    def template_dir_path(self) -> Path:
        p = Path(self.template_storage_dir)
        return p if p.is_absolute() else BASE_DIR / p

    @property
    def generated_dir_path(self) -> Path:
        p = Path(self.generated_storage_dir)
        return p if p.is_absolute() else BASE_DIR / p


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.template_dir_path.mkdir(parents=True, exist_ok=True)
    settings.generated_dir_path.mkdir(parents=True, exist_ok=True)
    return settings
