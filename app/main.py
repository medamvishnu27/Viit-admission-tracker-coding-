import logging
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from sqlalchemy import text

from app.admin_api import router as admin_router
from app.analytics.router import router as analytics_router
from app.auth import DEFAULT_SECRET, router as auth_router
from app.chatbot.router import router as chat_router
from app.config import get_settings
from app.db.session import engine
from app.ratelimit import limiter
from app.staff_api import router as staff_router
from app.steps import router as steps_router
from app.student_api import router as student_router
from app.verification.router import router as verification_router

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("viit")

settings = get_settings()
if settings.jwt_secret == DEFAULT_SECRET:
    log.warning("JWT_SECRET is not set: staff login is disabled until you set it in .env")
app = FastAPI(title="VIIT Admission Management Agent", version="0.5.0")

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_list,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(chat_router)
app.include_router(auth_router)
app.include_router(verification_router)
app.include_router(staff_router)
app.include_router(analytics_router)
app.include_router(admin_router)
app.include_router(student_router)
app.include_router(steps_router)
STATIC = Path(__file__).parent / "static"
app.mount("/widget", StaticFiles(directory=STATIC, html=True), name="widget")
app.mount("/app", StaticFiles(directory=STATIC / "app", html=True), name="web")


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    if request.url.path.startswith("/app"):
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
            "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'"
        )
        response.headers["X-Frame-Options"] = "DENY"
    return response


REQUIRED_MIGRATIONS = {
    # migration file -> one column it adds (checked at startup so a missing migration is obvious)
    "004_power_features.sql": ("handoffs", "responded_at"),
}


@app.on_event("startup")
def check_schema() -> None:
    if not settings.google_api_key.strip():
        log.error("GOOGLE_API_KEY is not set: every chat question will be handed to a counsellor "
                  "(reason 'assistant_error') and documents cannot be read. Set it in the host's environment.")
    elif settings.google_api_key != settings.google_api_key.strip() or settings.google_api_key[:1] in "\"'":
        log.error("GOOGLE_API_KEY has spaces or quotes around it. Paste only the key itself.")
    if settings.storage_backend == "supabase" and not settings.supabase_service_key.strip():
        log.error("STORAGE_BACKEND=supabase but SUPABASE_SERVICE_KEY is not set: uploads will fail.")
    elif settings.storage_backend not in ("local", "supabase"):
        log.error("STORAGE_BACKEND must be 'local' or 'supabase', not %r", settings.storage_backend)
    try:
        with engine.connect() as conn:
            for name, (table, column) in REQUIRED_MIGRATIONS.items():
                found = conn.execute(
                    text("SELECT 1 FROM information_schema.columns WHERE table_schema = 'public' "
                         "AND table_name = :t AND column_name = :c"),
                    {"t": table, "c": column},
                ).first()
                if not found:
                    log.error("DATABASE IS OUT OF DATE: run app/db/migrations/%s in the Supabase SQL Editor. "
                              "Until then several staff pages return 500 errors.", name)
    except Exception:
        log.warning("Could not check the database schema at startup", exc_info=True)


@app.get("/", include_in_schema=False)
def home():
    return RedirectResponse("/app/")

@app.get("/health")
def health():
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"status": "ok"}
    except Exception as e:
        log.exception("DB check failed")
        raise HTTPException(status_code=503, detail=f"DB error: {type(e).__name__}")
