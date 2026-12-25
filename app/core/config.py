"""Application configuration settings for EvalForge Orchestrator."""

from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """EvalForge Orchestrator Configuration."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    ENVIRONMENT: str = "development"
    LOG_LEVEL: str = "INFO"
    APP_HOST: str = "0.0.0.0"
    APP_PORT: int = 8008
    PROJECT_NAME: str = "evalforge-orchestrator"
    API_V1_PREFIX: str = "/api/v1"
    CONTRACT_VERSION: str = "1.0.0"

    # Database Configuration (PostgreSQL canonical, SQLite async dev fallback)
    DATABASE_URL: str = "sqlite+aiosqlite:///./evalforge_orchestrator.db"
    DB_ECHO: bool = False

    # Downstream Service URLs and Timeouts
    P01_BASE_URL: str = "http://localhost:8000"
    P01_TIMEOUT_SECONDS: float = 30.0

    P02_BASE_URL: str = "http://localhost:8001"
    P02_TIMEOUT_SECONDS: float = 30.0

    P03_BASE_URL: str = "http://localhost:8002"
    P03_TIMEOUT_SECONDS: float = 45.0

    P04_BASE_URL: str = "http://localhost:8003"
    P04_TIMEOUT_SECONDS: float = 60.0

    P05_BASE_URL: str = "http://localhost:8004"
    P05_TIMEOUT_SECONDS: float = 30.0
    P05_SIMULATED_MODE: bool = False

    # Inter-Service Security
    SERVICE_SECRET_TOKEN: str = Field(
        default="dev_secret_token_123",
        validation_alias=AliasChoices(
            "SERVICE_SECRET_TOKEN",
            "SERVICE_TOKEN",
            "EVALFORGE_SERVICE_TOKEN",
        ),
    )

    # Optional Per-Service Overrides for Fine-Grained Credential Isolation
    P01_SERVICE_TOKEN: str | None = Field(default=None, validation_alias=AliasChoices("P01_SERVICE_TOKEN"))
    P02_SERVICE_TOKEN: str | None = Field(default=None, validation_alias=AliasChoices("P02_SERVICE_TOKEN"))
    P03_SERVICE_TOKEN: str | None = Field(default=None, validation_alias=AliasChoices("P03_SERVICE_TOKEN"))
    P04_SERVICE_TOKEN: str | None = Field(default=None, validation_alias=AliasChoices("P04_SERVICE_TOKEN"))
    P05_SERVICE_TOKEN: str | None = Field(default=None, validation_alias=AliasChoices("P05_SERVICE_TOKEN"))

    @property
    def p01_token(self) -> str:
        return self.P01_SERVICE_TOKEN or self.SERVICE_SECRET_TOKEN

    @property
    def p02_token(self) -> str:
        return self.P02_SERVICE_TOKEN or self.SERVICE_SECRET_TOKEN

    @property
    def p03_token(self) -> str:
        return self.P03_SERVICE_TOKEN or self.SERVICE_SECRET_TOKEN

    @property
    def p04_token(self) -> str:
        return self.P04_SERVICE_TOKEN or self.SERVICE_SECRET_TOKEN

    @property
    def p05_token(self) -> str:
        return self.P05_SERVICE_TOKEN or self.SERVICE_SECRET_TOKEN

    # CORS Configuration (comma-separated allowed origins; avoid "*" in production)
    CORS_ALLOWED_ORIGINS: str = "http://localhost:3000,http://127.0.0.1:3000,http://localhost:8008"

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.CORS_ALLOWED_ORIGINS.split(",") if o.strip()]

    @model_validator(mode="after")
    def validate_production_credentials(self) -> "Settings":
        if (self.ENVIRONMENT or "").strip().lower() == "production":
            insecure_defaults = {
                "",
                "dev_secret_token_123",
                "prod_secret_token_123",
                "default_secret",
                "changeme",
                "secret",
                "password",
            }
            service_token = (self.SERVICE_SECRET_TOKEN or "").strip()
            if service_token in insecure_defaults or len(service_token) < 16:
                raise ValueError(
                    "Insecure production configuration: SERVICE_SECRET_TOKEN must be at least 16 characters and not a default placeholder in production mode"
                )
            for key, val in [
                ("P01_SERVICE_TOKEN", self.P01_SERVICE_TOKEN),
                ("P02_SERVICE_TOKEN", self.P02_SERVICE_TOKEN),
                ("P03_SERVICE_TOKEN", self.P03_SERVICE_TOKEN),
                ("P04_SERVICE_TOKEN", self.P04_SERVICE_TOKEN),
                ("P05_SERVICE_TOKEN", self.P05_SERVICE_TOKEN),
            ]:
                if val is not None:
                    stripped = val.strip()
                    if stripped in insecure_defaults or len(stripped) < 16:
                        raise ValueError(
                            f"Insecure production configuration: {key} must be at least 16 characters and not use default placeholder values in production mode"
                        )
        return self

    # Optional in-process durable dispatch worker (disabled by default to avoid racing inline /execute)
    ENABLE_DISPATCH_WORKER: bool = False
    DISPATCH_WORKER_POLL_INTERVAL_SECONDS: float = 1.0
    DISPATCH_WORKER_LEASE_SECONDS: int = 60

    # Artifact Storage
    ARTIFACT_STORAGE_PATH: str = "./storage/artifacts"

    @property
    def artifact_path(self) -> Path:
        path = Path(self.ARTIFACT_STORAGE_PATH)
        path.mkdir(parents=True, exist_ok=True)
        return path


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings singleton."""
    return Settings()
