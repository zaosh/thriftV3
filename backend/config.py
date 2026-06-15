"""
Application configuration via pydantic-settings.

Production-critical variables have NO defaults — startup raises if absent.
References: I-11, I-12 from deep_system_review.md.
"""
from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ── Mandatory, no defaults (I-12) ─────────────────────────────────────────
    APP_ENV: str                   # "development" | "production" — no default
    SECRET_KEY: str                # ≥32 chars — no default
    DATABASE_URL: str              # no default

    # Optional — CV and image serving degrade gracefully when absent
    OPENAI_API_KEY: str = ""
    IMAGE_BASE_URL: str = "http://localhost/images"

    # ── Auth ──────────────────────────────────────────────────────────────────
    ACCESS_TOKEN_EXPIRE_HOURS: int = 8
    ALGORITHM: str = "HS256"
    BCRYPT_ROUNDS: int = 12

    # ── Login rate limiting ─────────────────────────────────────────────────
    # Disabled for now (ops request). To re-enable, set LOGIN_RATE_LIMIT_ENABLED=true
    # and tune attempts/window (e.g. window 7200 = 2 hours) in .env.
    LOGIN_RATE_LIMIT_ENABLED: bool = False
    LOGIN_RATE_LIMIT_ATTEMPTS: int = 5
    LOGIN_RATE_LIMIT_WINDOW_SECONDS: int = 900

    # ── Server ────────────────────────────────────────────────────────────────
    ALLOWED_ORIGINS: str = "http://localhost:3000,http://localhost:5173"
    LOG_LEVEL: str = "INFO"

    # ── Database ──────────────────────────────────────────────────────────────
    DB_POOL_SIZE: int = 20
    DB_MAX_OVERFLOW: int = 40

    # ── Redis ─────────────────────────────────────────────────────────────────
    REDIS_URL: str = "redis://redis:6379/0"

    # ── Storage ───────────────────────────────────────────────────────────────
    IMAGE_STORAGE_PATH: str = "/data/images"
    STORAGE_BACKEND: str = "local"      # "local" | "s3"
    S3_BUCKET_NAME: str = ""
    AWS_REGION: str = "us-east-1"

    # ── CV ────────────────────────────────────────────────────────────────────
    HUGGINGFACE_API_KEY: str = ""
    CV_PHASE_A_MODEL: str = "gpt-4o-mini"
    CV_PHASE_B_MODEL: str = "gpt-4o"
    CV_FASHION_MODEL: str = "patrickjohncyh/fashion-clip"
    CV_IMAGE_SIZE_PHASE_A: int = 512
    CV_IMAGE_SIZE_PHASE_B: int = 768
    CV_CONFIDENCE_THRESHOLD: float = 0.4
    CV_PROCESSING_TIMEOUT: float = 30.0
    CV_PHASE_B_TRIGGER_DAYS: int = 7
    CV_STILLNESS_THRESHOLD_MS: int = 800
    CV_MOTION_THRESHOLD_PCT: int = 15
    PHASE_B_SCHEDULE_HOUR: int = 2

    # ── Printer ───────────────────────────────────────────────────────────────
    PRINTER_HOST: str = "192.168.1.100"
    PRINTER_PORT: int = 9100
    PRINTER_TIMEOUT: float = 3.0
    LABEL_WIDTH_MM: int = 57
    LABEL_HEIGHT_MM: int = 32

    # ── Internal ──────────────────────────────────────────────────────────────
    TEMP_IMAGE_TTL_SECONDS: int = 600
    PRINT_QUEUE_MAX_ATTEMPTS: int = 10
    BARCODE_PREFIX: str = "THR"

    # ── Validators ────────────────────────────────────────────────────────────

    @field_validator("APP_ENV")
    @classmethod
    def validate_app_env(cls, v: str) -> str:
        if v not in ("development", "production"):
            raise ValueError(
                f"APP_ENV must be 'development' or 'production', got '{v}'"
            )
        return v

    @field_validator("SECRET_KEY")
    @classmethod
    def validate_secret_key(cls, v: str) -> str:
        if len(v) < 32:
            raise ValueError(
                f"SECRET_KEY must be at least 32 characters (got {len(v)}). "
                "Generate with: openssl rand -hex 32"
            )
        return v

    @model_validator(mode="after")
    def validate_production_image_url(self) -> "Settings":
        if self.APP_ENV == "production" and (
            "localhost" in self.IMAGE_BASE_URL
            or "127.0.0.1" in self.IMAGE_BASE_URL
        ):
            raise ValueError(
                "IMAGE_BASE_URL must not reference localhost or 127.0.0.1 "
                "when APP_ENV=production (I-11)"
            )
        return self

    # ── Convenience properties ────────────────────────────────────────────────

    @property
    def is_production(self) -> bool:
        return self.APP_ENV == "production"

    @property
    def allowed_origins_list(self) -> list[str]:
        return [o.strip() for o in self.ALLOWED_ORIGINS.split(",") if o.strip()]


settings = Settings()
