import logging
from pathlib import Path

from pydantic import Field, PostgresDsn, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).parent.resolve()
log = logging.getLogger(__name__)


class Settings(BaseSettings):
    # Environment only: mise provides it on the host, Docker Compose in containers.
    model_config = SettingsConfigDict(extra="ignore")

    VERSION: str = "1.0"
    DOCS_URL: str = "/docs"
    REDOC_URL: str = "/redocs"
    SECRET_KEY: str = Field(..., min_length=1)

    # URL
    API_V1_STR: str = "/api/v1"
    ENV: str = "dev"
    RELOAD: bool = True
    CORS_ORIGINS: str = "http://localhost:3000"

    TESTING: bool = False

    # DATABASE
    APP_DB_HOST: str = "dbapp"
    APP_DB_PORT: int = 5432
    APP_DB_USER: str = "dbuser"
    APP_DB_PASSWORD: str = "dbpassword"
    APP_DB_NAME: str = "dbname"
    DB_ECHO: bool = False

    # AUTH (JWT via AuthX)
    # Signing key for access/refresh JWTs. Falls back to SECRET_KEY when empty (see AUTH_JWT_SIGNING_KEY).
    AUTH_JWT_SECRET_KEY: str = ""
    # Where tokens are read from: "headers", "cookies", or "headers,cookies".
    AUTH_TOKEN_LOCATION: str = "headers"
    AUTH_ACCESS_TOKEN_EXPIRES_MINUTES: int = 15
    AUTH_REFRESH_TOKEN_EXPIRES_DAYS: int = 7
    AUTH_COOKIE_SECURE: bool = True
    AUTH_COOKIE_SAMESITE: str = "lax"

    REDIS_HOST: str = "redis"
    REDIS_PORT: int = 6379
    REDIS_DB: int = 0

    PREFECT_DB_USER: str = "prefect"
    PREFECT_DB_PASSWORD: str = "prefect"
    PREFECT_DB_NAME: str = "prefect"
    PREFECT_DB_HOST: str = "prefectdb"
    PREFECT_DB_PORT: int = 5432
    PREFECT_API_URL: str = "http://prefect-server:4200/api"
    WORK_POOL_NAME: str = "my-docker-pool"
    WORK_QUEUE_NAME: str = "my-docker-queue"

    DEFAULT_USER: str = "fastapi@example.com"
    DEFAULT_USER_ROLE: str = "admin"
    DEFAULT_USER_PASSWORD: str = "changeme123"

    # Observability (Pydantic Logfire)
    # Cloud mode: set LOGFIRE_TOKEN (after `logfire auth`) and LOGFIRE_SEND_TO_LOGFIRE=true.
    # Hybrid mode (OTLP to SigNoz): set LOGFIRE_SEND_TO_LOGFIRE=false and
    #   OTEL_EXPORTER_OTLP_TRACES_ENDPOINT=http://signoz:4318/v1/traces (and optionally METRICS).
    # Defaults to False: must be explicitly opted-in (avoids auth errors on CI/tests).
    LOGFIRE_SERVICE_NAME: str = "fastapi-template"
    LOGFIRE_SEND_TO_LOGFIRE: bool = False
    LOGFIRE_TOKEN: str = ""

    @property
    def DB_BASE(self):
        return self.APP_DB_NAME

    @property
    def DB_URL(self) -> PostgresDsn:
        """
        Assemble Database URL from settings.

        :return: Database URL.
        """
        return PostgresDsn(
            url=(
                f"postgresql+asyncpg://{self.APP_DB_USER}:"
                f"{self.APP_DB_PASSWORD}@{self.APP_DB_HOST}:"
                f"{self.APP_DB_PORT}/{self.DB_BASE}"
            )
        )

    @property
    def DB_URL_SYNC(self) -> str:
        """
        Assemble synchronous Database URL for Alembic.

        :return: Synchronous Database URL.
        """
        return (
            f"postgresql://{self.APP_DB_USER}:{self.APP_DB_PASSWORD}"
            f"@{self.APP_DB_HOST}:{self.APP_DB_PORT}/{self.DB_BASE}"
        )

    @property
    def ALLOWED_CORS_ORIGINS(self) -> list[str]:
        """
        Transform comma separated CORS origins to list.

        :return: Allowed cors origins as list.
        """
        return self.CORS_ORIGINS.split(",")

    @property
    def AUTH_JWT_SIGNING_KEY(self) -> str:
        """JWT signing key, falling back to SECRET_KEY when AUTH_JWT_SECRET_KEY is unset."""
        return self.AUTH_JWT_SECRET_KEY or self.SECRET_KEY

    @property
    def AUTH_TOKEN_LOCATIONS(self) -> list[str]:
        """Parse comma separated token locations (e.g. "headers,cookies") into a list."""
        return [loc.strip() for loc in self.AUTH_TOKEN_LOCATION.split(",") if loc.strip()]

    @property
    def AUTH_COOKIE_CSRF_PROTECT(self) -> bool:
        """CSRF protection is required whenever tokens can be read from cookies."""
        return "cookies" in self.AUTH_TOKEN_LOCATIONS


# A required value that is empty is as unusable as one that is absent.
ABSENT_ERRORS = frozenset({"missing", "string_too_short"})


def load_settings() -> Settings:
    try:
        return Settings()
    except ValidationError as exc:
        absent = sorted(str(error["loc"][0]) for error in exc.errors() if error["type"] in ABSENT_ERRORS)
        if not absent:
            raise
        raise RuntimeError(
            f"Required settings are missing or empty: {', '.join(absent)}. On the host, run through mise "
            "(`mise run <task>`, or a shell where mise is activated); in a container, provide them "
            "as environment variables (Docker Compose reads .env)."
        ) from exc


settings = load_settings()
