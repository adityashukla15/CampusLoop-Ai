from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    APP_NAME: str = "CampusLoop AI"
    APP_ENV: Literal["development", "testing", "production"] = "development"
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

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    @field_validator("ML_ARTIFACTS_DIR", mode="before")
    @classmethod
    def validate_ml_artifacts_dir(cls, value: object) -> Path:
        if value is None or not str(value).strip():
            raise ValueError("ML_ARTIFACTS_DIR must be a non-empty path.")
        return Path(value).expanduser()

    @model_validator(mode="after")
    def validate_environment(self) -> "Settings":
        env = self.APP_ENV

        if self.DEBUG is not None:
            if env == "production" and self.DEBUG:
                raise ValueError(
                    "DEBUG must be false or omitted in production."
                )
        else:
            self.DEBUG = env == "development"

        if env == "testing":
            self.DEBUG = False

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

        if env == "production":
            if not self.FIREBASE_PROJECT_ID:
                raise ValueError(
                    "FIREBASE_PROJECT_ID is required in production."
                )
            if not self.CORS_ORIGINS:
                raise ValueError(
                    "CORS_ORIGINS must be configured in production."
                )
            production_origins = [*self.CORS_ORIGINS, *self.CORS_PREVIEW_ORIGINS]
            for origin in production_origins:
                try:
                    parsed_origin = urlsplit(origin)
                    port = parsed_origin.port
                    valid_origin = (
                        origin == origin.strip()
                        and parsed_origin.scheme.lower() == "https"
                        and bool(parsed_origin.hostname)
                        and parsed_origin.hostname != "*"
                        and parsed_origin.username is None
                        and parsed_origin.password is None
                        and (port is None or 1 <= port <= 65535)
                        and not parsed_origin.path
                        and not parsed_origin.query
                        and not parsed_origin.fragment
                    )
                except ValueError:
                    valid_origin = False
                if not valid_origin:
                    raise ValueError(
                        "Production CORS_ORIGINS must contain only HTTPS origins."
                    )

            if (
                self.USE_FIREBASE_EMULATORS
                or self.FIRESTORE_EMULATOR_HOST
                or self.FIREBASE_AUTH_EMULATOR_HOST
            ):
                raise ValueError(
                    "Firebase emulators cannot be enabled in production."
                )

        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()