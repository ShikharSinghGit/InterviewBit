"""Application settings.

All configuration comes from environment variables (optionally a local `.env`).
Secrets (API keys, DB passwords) must never be committed: `.env` is git-ignored and
`.env.example` documents every variable.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, computed_field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

API_ROOT = Path(__file__).resolve().parents[2]  # apps/api
REPO_ROOT = API_ROOT.parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(REPO_ROOT / ".env", API_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    env: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"
    log_json: bool = False

    # --- Database -------------------------------------------------------------------
    database_url: str = "postgresql+asyncpg://localhost:5432/interviewready"
    db_echo: bool = False

    # --- Sessions & cookies ---------------------------------------------------------
    session_cookie_name: str = "ir_session"
    csrf_cookie_name: str = "ir_csrf"
    csrf_header_name: str = "X-CSRF-Token"
    # Secure=True is the default. Chrome/Firefox accept Secure cookies on http://localhost.
    cookie_secure: bool = True
    session_absolute_ttl_hours: int = Field(default=24 * 14, ge=1)  # hard expiry: 14 days
    session_idle_ttl_minutes: int = Field(default=60 * 24 * 3, ge=5)  # idle expiry: 3 days
    session_touch_interval_seconds: int = 300  # how often last_seen_at is refreshed

    # --- Request trust ----------------------------------------------------------------
    # Browser origins allowed to make state-changing requests (the Next.js app).
    allowed_origins: list[str] = ["http://localhost:3100", "http://127.0.0.1:3100"]
    # Direct peers whose X-Forwarded-For header we trust (the Next.js dev server proxy).
    trusted_proxies: list[str] = ["127.0.0.1", "::1"]

    # --- Login rate limiting --------------------------------------------------------
    login_max_failures_per_email: int = 5
    login_max_failures_per_ip: int = 20
    login_window_minutes: int = 15
    register_max_per_ip: int = 10

    # --- AI ---------------------------------------------------------------------------
    ai_config_path: Path = REPO_ROOT / "config" / "ai.yaml"
    plans_path: Path = REPO_ROOT / "config" / "plans.yaml"

    # --- Files & resumes ---------------------------------------------------------------
    storage_dir: Path = REPO_ROOT / "storage"  # git-ignored; outside any web root
    resume_max_bytes: int = 5 * 1024 * 1024
    resume_max_pages: int = 10
    resume_max_chars: int = 30_000  # text sent to the model is capped (context + latency)
    resume_min_chars: int = 200  # less than this = likely scanned/image-only
    resume_ocr_enabled: bool = True  # scanned PDFs → local vision model (purpose "vision")
    resume_ocr_max_pages: int = 3  # ~20-60 s per page on a local 7B vision model
    resumes_per_user_limit: int = 10

    # --- Preparation kits (generation size bounds: latency on a local model) ------------
    kit_max_skills: int = Field(default=6, ge=2, le=12)
    kit_max_topics_per_skill: int = Field(default=7, ge=3, le=12)
    kit_questions_per_topic: int = Field(default=2, ge=1, le=5)

    # --- Email (M9): verification + password reset. No provider integrated: "console" logs
    # messages (dev only); "smtp" uses any relay you configure later. -------------------------
    app_base_url: str = "http://localhost:3100"  # links in emails point here (the web app)
    email_provider: str = "console"  # console | smtp
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    smtp_from: str = "InterviewReady <no-reply@localhost>"
    smtp_starttls: bool = True
    email_verify_ttl_hours: int = 48
    password_reset_ttl_minutes: int = 30
    password_resets_per_hour: int = 3  # per account (plus the per-IP sign-up/reset limit)
    verification_emails_per_hour: int = 3

    # Per-user quotas live in config/plans.yaml (M9), enforced by app.modules.plans.
    mentor_image_max_bytes: int = 8 * 1024 * 1024

    # --- Voice (M7): local by default; switch providers via env --------------------------
    stt_provider: str = "mlx_whisper"
    stt_model: str = "mlx-community/whisper-large-v3-turbo"
    tts_provider: str = "kokoro"
    tts_model_path: Path = REPO_ROOT / "models" / "kokoro" / "kokoro-v1.0.int8.onnx"
    tts_voices_path: Path = REPO_ROOT / "models" / "kokoro" / "voices-v1.0.bin"
    tts_default_voice: str = "af_heart"
    voice_max_seconds: int = 150  # per uploaded answer segment (~4.8 MB of 16 kHz PCM)

    # --- Image generation (M8): OFF by default. "comfyui" needs a running ComfyUI + SDXL ------
    image_provider: str = "none"  # none | comfyui
    comfyui_url: str = "http://127.0.0.1:8188"
    image_model: str = "sd_xl_base_1.0.safetensors"  # checkpoint name inside ComfyUI
    image_steps: int = Field(default=25, ge=1, le=80)
    image_timeout_s: int = 600

    @computed_field  # type: ignore[prop-decorator]
    @property
    def procrastinate_conninfo(self) -> str:
        """libpq-style DSN for procrastinate (psycopg), derived from DATABASE_URL."""
        return self.database_url.replace("postgresql+asyncpg://", "postgresql://", 1)

    @property
    def is_production(self) -> bool:
        return self.env == "production"

    @model_validator(mode="after")
    def _production_guards(self) -> Settings:
        """Refuse to start in production with development-only settings."""
        if self.env != "production":
            return self
        problems = []
        if not self.cookie_secure:
            problems.append("COOKIE_SECURE must be true")
        if self.email_provider == "console":
            problems.append("EMAIL_PROVIDER=console would write reset links to logs; use smtp")
        if not self.app_base_url.startswith("https://"):
            problems.append("APP_BASE_URL must be https://")
        if any(o.startswith("http://") for o in self.allowed_origins):
            problems.append("ALLOWED_ORIGINS must all be https://")
        if problems:
            raise ValueError("Unsafe production configuration: " + "; ".join(problems))
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
