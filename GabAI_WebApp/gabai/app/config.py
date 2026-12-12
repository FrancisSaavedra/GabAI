"""Application configuration loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    app_name: str = "GabAI - City Civil Registrar's Office, Santo Tomas City, Batangas"
    app_env: str = "development"
    debug: bool = False

    database_url: str = "postgresql+psycopg://postgres:postgres@localhost:5432/gabai_db"

    secret_key: str = "dev-only-change-this-secret-key-before-production-32chars"
    session_cookie_name: str = "gabai_session"
    session_max_age_seconds: int = 28800
    cookie_secure: bool = False

    retention_hours: int = 24

    template_storage_dir: str = "storage/templates"
    generated_storage_dir: str = "storage/generated"

    stt_provider: str = "none"
    stt_api_key: str = ""
    stt_model: str = "whisper-1"
    stt_language: str = "tl"

    # AI Dialogue & Normalization (Google Gemini recommended)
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
