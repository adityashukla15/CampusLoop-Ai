"""Provide config application functionality."""

from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Represent Settings data and behavior."""

    APP_NAME: str = "CampusLoop AI"
    APP_ENV: Literal["development", "testing", "production"] = "development"
    APP_COMPONENT: Literal["api", "notification-worker"] = "api"
    DEBUG: bool | None = None

    API_V1_PREFIX: str = "/api/v1"

    FRONTEND_URL: str = "http://localhost:5173"

    CORS_ORIGINS: list[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]
    CORS_PREVIEW_ORIGINS: list[str] = []

    FIREBASE_PROJECT_ID: str | None = None

    GOOGLE_APPLICATION_CREDENTIALS: str | None = None
    FIRESTORE_EMULATOR_HOST: str | None = None
    FIREBASE_AUTH_EMULATOR_HOST: str | None = None
    USE_FIREBASE_EMULATORS: bool = False
    LOG_LEVEL: str = "INFO"

    DATABASE_URL: str | None = None
    DEVELOPMENT_DATABASE_URL: str = (
        "postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/campusloop_dev"
    )
    TEST_DATABASE_URL: str = (
        "postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/campusloop_test"
    )
    POSTGRES_READY_CHECK_ENABLED: bool = False

    AUTH_V2_ENABLED: bool = True
    AUTH_V2_ACCESS_TOKEN_SECRET: str | None = None
    AUTH_V2_REFRESH_TOKEN_SECRET: str | None = None
    AUTH_V2_PASSWORD_RESET_SECRET: str | None = None
    AUTH_V2_ACCESS_TOKEN_MINUTES: int = Field(default=15, ge=1, le=60)
    AUTH_V2_REFRESH_TOKEN_DAYS: int = Field(default=14, ge=1, le=30)
    AUTH_V2_PASSWORD_RESET_MINUTES: int = Field(default=30, ge=5, le=1440)
    AUTH_V2_ISSUER: str = "campusloop-api"
    AUTH_V2_AUDIENCE: str = "campusloop-web"
    AUTH_V2_COOKIE_NAME: str = "campusloop_refresh"
    AUTH_V2_COOKIE_SECURE: bool = False
    AUTH_V2_COOKIE_SAMESITE: Literal["lax", "strict", "none"] | None = None
    AUTH_V2_CSRF_COOKIE_NAME: str = "campusloop_csrf"

    MIGRATION_MODE: Literal["firebase", "dual", "postgres"] = "postgres"
    FIREBASE_COMPATIBILITY_ROUTES_ENABLED: bool | None = None
    MIGRATION_FEATURES: list[str] = [
        "auth",
        "campuses",
        "queues",
        "lost-found",
        "announcements",
        "events",
        "notifications",
    ]

    ML_ARTIFACTS_DIR: Path = Path(__file__).resolve().parents[2] / ".artifacts"
    RATE_LIMIT_ENABLED: bool = True
    RATE_LIMIT_AUTH_REQUESTS: int = Field(default=10, ge=1, le=1000)
    RATE_LIMIT_AUTH_WINDOW_SECONDS: int = Field(default=60, ge=1, le=86400)
    RATE_LIMIT_QUEUE_WRITE_REQUESTS: int = Field(default=30, ge=1, le=1000)
    RATE_LIMIT_QUEUE_WRITE_WINDOW_SECONDS: int = Field(default=60, ge=1, le=86400)
    RATE_LIMIT_UPLOAD_REQUESTS: int = Field(default=5, ge=1, le=1000)
    RATE_LIMIT_UPLOAD_WINDOW_SECONDS: int = Field(default=60, ge=1, le=86400)
    RATE_LIMIT_WRITE_REQUESTS: int = Field(default=30, ge=1, le=1000)
    RATE_LIMIT_WRITE_WINDOW_SECONDS: int = Field(default=60, ge=1, le=86400)
    RATE_LIMIT_MAX_TRACKED_KEYS: int = Field(default=10_000, ge=100, le=1_000_000)
    NOTIFICATION_OUTBOX_MAX_ATTEMPTS: int = Field(default=5, ge=1, le=20)
    NOTIFICATION_OUTBOX_BATCH_SIZE: int = Field(default=50, ge=1, le=500)
    NOTIFICATION_OUTBOX_BASE_BACKOFF_SECONDS: int = Field(
        default=5,
        ge=1,
    )
    NOTIFICATION_OUTBOX_MAX_BACKOFF_SECONDS: int = Field(
        default=3600,
        ge=1,
    )
    NOTIFICATION_OUTBOX_STALE_AFTER_SECONDS: int = Field(
        default=300,
        ge=30,
    )
    NOTIFICATION_OUTBOX_POLL_INTERVAL_SECONDS: int = Field(
        default=5,
        ge=1,
        le=3600,
    )

    IMAGEKIT_PUBLIC_KEY: str | None = None
    IMAGEKIT_PRIVATE_KEY: str | None = None
    IMAGEKIT_URL_ENDPOINT: str | None = None
    IMAGEKIT_SIGNED_URL_EXPIRY_SECONDS: int = 120
    WEB_PUSH_ENABLED: bool = False
    WEB_PUSH_PUBLIC_KEY: str | None = None
    WEB_PUSH_PRIVATE_KEY: str | None = None
    WEB_PUSH_SUBJECT: str | None = None
    WEB_PUSH_TIMEOUT_SECONDS: int = Field(default=10, ge=1, le=60)
    DEVICE_SUBSCRIPTION_ENCRYPTION_KEY: str | None = None
    FCM_ENABLED: bool = False
    # Kept as a fallback so existing encrypted FCM tokens remain decryptable.
    FCM_DEVICE_TOKEN_ENCRYPTION_KEY: str | None = None
    SMTP_HOST: str | None = None
    SMTP_PORT: int = Field(default=587, ge=1, le=65535)
    SMTP_USERNAME: str | None = None
    SMTP_PASSWORD: str | None = None
    SMTP_FROM_EMAIL: str | None = None
    SMTP_USE_SSL: bool = False
    SMTP_STARTTLS: bool = True

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    @field_validator("ML_ARTIFACTS_DIR", mode="before")
    @classmethod
    def validate_ml_artifacts_dir(cls, value: object) -> Path:
        """Validate ml artifacts dir."""
        if value is None or not str(value).strip():
            raise ValueError("ML_ARTIFACTS_DIR must be a non-empty path.")
        return Path(value).expanduser()

    @field_validator(
        "DATABASE_URL", "DEVELOPMENT_DATABASE_URL", "TEST_DATABASE_URL", mode="before"
    )
    @classmethod
    def normalize_database_url(cls, value: object) -> str | None:
        """Perform the normalize database url operation."""
        if value is None:
            return None
        normalized = str(value).strip()
        if not normalized:
            return None
        if normalized.startswith("postgres://"):
            return normalized.replace("postgres://", "postgresql+asyncpg://", 1)
        if normalized.startswith("postgresql://"):
            return normalized.replace("postgresql://", "postgresql+asyncpg://", 1)
        if "+asyncpg" not in normalized:
            raise ValueError("PostgreSQL URLs must use the asyncpg SQLAlchemy dialect.")
        return normalized

    def get_database_url(self) -> str | None:
        """Return database url."""
        if self.DATABASE_URL:
            return self.DATABASE_URL
        if self.APP_ENV == "testing":
            return self.TEST_DATABASE_URL
        if self.APP_ENV == "development":
            return self.DEVELOPMENT_DATABASE_URL
        return None

    @model_validator(mode="after")
    def validate_environment(self) -> "Settings":
        """Validate environment."""
        env = self.APP_ENV

        if self.FIREBASE_COMPATIBILITY_ROUTES_ENABLED is None:
            self.FIREBASE_COMPATIBILITY_ROUTES_ENABLED = env == "testing"

        normalized_features = []
        allowed_features = {
            "auth",
            "campuses",
            "queues",
            "lost-found",
            "announcements",
            "events",
            "notifications",
        }
        for feature in self.MIGRATION_FEATURES:
            normalized = str(feature).strip().lower()
            if normalized not in allowed_features:
                raise ValueError(f"Unsupported MIGRATION_FEATURES value: {feature}")
            if normalized not in normalized_features:
                normalized_features.append(normalized)
        self.MIGRATION_FEATURES = normalized_features

        if self.MIGRATION_MODE == "postgres" and "auth" not in normalized_features:
            raise ValueError(
                "PostgreSQL migration mode requires auth in MIGRATION_FEATURES."
            )

        if self.DEBUG is not None:
            if env == "production" and self.DEBUG:
                raise ValueError("DEBUG must be false or omitted in production.")
        else:
            self.DEBUG = env == "development"

        if env == "testing":
            self.DEBUG = False
            for origin in ("http://localhost:5173", "http://127.0.0.1:5173"):
                if origin not in self.CORS_ORIGINS:
                    self.CORS_ORIGINS.append(origin)

        if self.AUTH_V2_COOKIE_SAMESITE is None:
            self.AUTH_V2_COOKIE_SAMESITE = "none" if env == "production" else "lax"

        if self.APP_COMPONENT == "api":
            for origin in [*self.CORS_ORIGINS, *self.CORS_PREVIEW_ORIGINS]:
                try:
                    parsed_origin = urlsplit(origin)
                    port = parsed_origin.port
                    valid_origin = (
                        origin == origin.strip()
                        and parsed_origin.scheme.lower() in {"http", "https"}
                        and bool(parsed_origin.hostname)
                        and "*" not in origin
                        and parsed_origin.username is None
                        and parsed_origin.password is None
                        and (port is None or 1 <= port <= 65535)
                        and not parsed_origin.path
                        and not parsed_origin.query
                        and not parsed_origin.fragment
                    )
                    if env == "production":
                        valid_origin = (
                            valid_origin and parsed_origin.scheme.lower() == "https"
                        )
                except ValueError:
                    valid_origin = False

                if not valid_origin:
                    message = (
                        "Production CORS_ORIGINS must contain only HTTPS origins."
                        if env == "production"
                        else "CORS origins must be exact HTTP or HTTPS origins."
                    )
                    raise ValueError(message)

        normalized_log_level = self.LOG_LEVEL.upper()
        valid_levels = {"CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG"}
        if normalized_log_level not in valid_levels:
            raise ValueError(
                "LOG_LEVEL must be one of CRITICAL, ERROR, WARNING, INFO, or DEBUG."
            )
        self.LOG_LEVEL = normalized_log_level

        if (
            self.NOTIFICATION_OUTBOX_MAX_BACKOFF_SECONDS
            < self.NOTIFICATION_OUTBOX_BASE_BACKOFF_SECONDS
        ):
            raise ValueError(
                "NOTIFICATION_OUTBOX_MAX_BACKOFF_SECONDS must be at least "
                "NOTIFICATION_OUTBOX_BASE_BACKOFF_SECONDS."
            )

        if bool(self.SMTP_USERNAME) != bool(self.SMTP_PASSWORD):
            raise ValueError(
                "SMTP_USERNAME and SMTP_PASSWORD must be configured together."
            )
        if self.SMTP_USE_SSL and self.SMTP_STARTTLS:
            raise ValueError("SMTP_USE_SSL and SMTP_STARTTLS cannot both be enabled.")

        if env == "production":
            if self.FIREBASE_COMPATIBILITY_ROUTES_ENABLED:
                raise ValueError(
                    "Firebase compatibility routes cannot be enabled in production."
                )
            if self.APP_COMPONENT == "notification-worker":
                if (
                    self.USE_FIREBASE_EMULATORS
                    or self.FIRESTORE_EMULATOR_HOST
                    or self.FIREBASE_AUTH_EMULATOR_HOST
                ):
                    raise ValueError(
                        "Firebase emulators cannot be enabled in production."
                    )
                if (
                    self.FCM_ENABLED or self.WEB_PUSH_ENABLED
                ) and not self.get_database_url():
                    raise ValueError(
                        "DATABASE_URL is required when a production push worker is enabled."
                    )
                return self
            if self.MIGRATION_MODE != "postgres":
                raise ValueError("MIGRATION_MODE must be postgres in production.")
            if not self.get_database_url():
                raise ValueError("DATABASE_URL is required in production.")
            if not self.AUTH_V2_ENABLED:
                raise ValueError("AUTH_V2_ENABLED must be true in production.")
            for secret_name in (
                "AUTH_V2_ACCESS_TOKEN_SECRET",
                "AUTH_V2_REFRESH_TOKEN_SECRET",
                "AUTH_V2_PASSWORD_RESET_SECRET",
            ):
                secret = getattr(self, secret_name)
                if not secret or len(secret) < 32:
                    raise ValueError(
                        f"{secret_name} must contain at least 32 characters in production."
                    )

            if not self.AUTH_V2_COOKIE_SECURE:
                raise ValueError("AUTH_V2_COOKIE_SECURE must be true in production.")
            if (
                self.AUTH_V2_COOKIE_SAMESITE == "none"
                and not self.AUTH_V2_COOKIE_SECURE
            ):
                raise ValueError("SameSite=None cookies require Secure cookies.")

            if not self.SMTP_HOST or not self.SMTP_FROM_EMAIL:
                raise ValueError(
                    "SMTP_HOST and SMTP_FROM_EMAIL are required in production."
                )
            if not (self.SMTP_USE_SSL or self.SMTP_STARTTLS):
                raise ValueError("Production SMTP delivery must use TLS.")

            try:
                frontend_url = urlsplit(self.FRONTEND_URL)
                valid_frontend_url = (
                    frontend_url.scheme.lower() == "https"
                    and bool(frontend_url.hostname)
                    and frontend_url.username is None
                    and frontend_url.password is None
                    and not frontend_url.query
                    and not frontend_url.fragment
                )
            except ValueError:
                valid_frontend_url = False
            if not valid_frontend_url:
                raise ValueError("FRONTEND_URL must be an HTTPS URL in production.")

            if not self.CORS_ORIGINS:
                raise ValueError("CORS_ORIGINS must be configured in production.")
            if (
                self.USE_FIREBASE_EMULATORS
                or self.FIRESTORE_EMULATOR_HOST
                or self.FIREBASE_AUTH_EMULATOR_HOST
            ):
                raise ValueError("Firebase emulators cannot be enabled in production.")

        return self


@lru_cache
def get_settings() -> Settings:
    """Return settings."""
    return Settings()


settings = get_settings()
