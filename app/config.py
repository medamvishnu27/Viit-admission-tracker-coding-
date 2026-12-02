from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://viit:viit_dev_pw@localhost:5432/viit_admissions"
    google_api_key: str = ""
    gemini_chat_model: str = "gemini-2.5-flash"
    gemini_embed_model: str = "gemini-embedding-001"
    gemini_fallback_models: str = "gemini-3.5-flash,gemini-3.1-flash-lite"
    gemini_timeout_seconds: int = 20
    embed_dim: int = 768

    jwt_secret: str = "change-me"
    jwt_expire_minutes: int = 480
    admin_email: str = ""
    admin_password: str = ""

    # Email sending (leave smtp_host empty to disable; EMAIL_MODE=console only logs the email)
    email_mode: str = "smtp"  # smtp | console
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""  # the official admissions address, e.g. admissions@viit.ac.in
    smtp_from_name: str = "VIIT Admissions"
    smtp_timeout_seconds: int = 15

    # WhatsApp Business (Meta Cloud API). Mode: off | console (log only) | cloud (real sending).
    # Business-initiated messages must use a template that Meta has approved.
    whatsapp_mode: str = "off"
    whatsapp_token: str = ""
    whatsapp_phone_number_id: str = ""
    whatsapp_api_version: str = "v21.0"
    whatsapp_template: str = "viit_admissions_update"  # approved template with ONE body variable {{1}}
    whatsapp_template_lang: str = "en"
    whatsapp_default_country_code: str = "91"
    whatsapp_timeout_seconds: int = 15

    # Uploaded certificate files: local (uploads/ folder) or supabase (private Storage bucket)
    storage_backend: str = "local"
    supabase_url: str = ""          # https://<project-ref>.supabase.co (worked out from DATABASE_URL if empty)
    supabase_service_key: str = ""  # service_role / secret key: SERVER ONLY, never in the browser
    supabase_bucket: str = "documents"

    retrieval_min_score: float = 0.55
    # Answers with confidence below min_score + this margin count as "low confidence" in the quality view
    quality_margin: float = 0.10
    handoff_sla_hours: int = 24
    reminder_days_ahead: int = 7
    chat_rate_limit: str = "20/minute"
    # Header holding the real visitor IP when hosted behind a proxy (Render: True-Client-IP). Empty = socket address.
    client_ip_header: str = ""
    cors_origins: str = "http://localhost:8501,http://localhost:8000"

    @property
    def chat_models(self) -> list[str]:
        names = [self.gemini_chat_model] + [m.strip() for m in self.gemini_fallback_models.split(",")]
        seen: list[str] = []
        for n in names:
            if n and n not in seen:
                seen.append(n)
        return seen

    @property
    def cors_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
