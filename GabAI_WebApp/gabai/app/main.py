"""FastAPI entrypoint for GabAI."""

from contextlib import asynccontextmanager
import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.config import get_settings
from app.db import SessionLocal, get_db, init_and_seed_db
from app.routers import admin, auth, resident, staff, voice
from app.services.cleanup import run_expired_session_cleanup

logger = logging.getLogger("gabai")
STATIC_DIR = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    if get_db not in app.dependency_overrides:
        settings = get_settings()
        try:
            init_and_seed_db(settings=settings)
            with SessionLocal() as db:
                run_expired_session_cleanup(db, actor_role="system")
        except Exception as exc:
            logger.warning("Database initialization skipped or failed at startup: %s", exc)
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version="1.0.0",
        lifespan=lifespan,
    )

    @app.middleware("http")
    async def security_headers_middleware(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        return response

    app.include_router(auth.router)
    app.include_router(resident.router)
    app.include_router(voice.router)
    app.include_router(staff.router)
    app.include_router(admin.router)

    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/health")
    def health():
        return {"status": "ok", "service": "gabai"}

    @app.get("/", include_in_schema=False)
    def resident_kiosk_page():
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/login", include_in_schema=False)
    def login_page():
        return FileResponse(STATIC_DIR / "login.html")

    @app.get("/staff", include_in_schema=False)
    def staff_page():
        return FileResponse(STATIC_DIR / "staff.html")

    @app.get("/admin", include_in_schema=False)
    def admin_page():
        return FileResponse(STATIC_DIR / "admin.html")

    return app


app = create_app()
