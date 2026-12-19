"""Application configuration loaded from environment variables."""

import logging
import secrets
from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)
_PLACEHOLDER_JWT_SECRET = "change-this-to-a-strong-random-secret-in-production"


BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "Intelligent Onboarding Agent"
    API_V1_PREFIX: str = "/api/v1"
    ENVIRONMENT: str = "development"

    MONGODB_URI: str = ""
    DATABASE_NAME: str = "intelligent_onboarding"

    JWT_SECRET: str = ""
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRE_MINUTES: int = 480

    GROQ_API_KEY: str = ""
    GROQ_MODEL: str = "openai/gpt-oss-20b"

    FRONTEND_URL: str = "http://localhost:5173"
    CORS_ORIGINS: str = ""

    ADMIN_EMAIL: str = ""
    ADMIN_PASSWORD: str = ""
    ADMIN_NAME: str = "System Administrator"

    UPLOAD_DIR: str = "protected_storage/uploads"
    CHROMA_DIR: str = "chroma_db"
    EMBEDDING_MODEL: str = "all-MiniLM-L6-v2"

    _ephemeral_jwt_secret: str = secrets.token_urlsafe(32)

    @property
    def is_production(self) -> bool:
        return self.ENVIRONMENT.strip().lower() == "production"

    @property
    def allowed_cors_origins(self) -> list[str]:
        origins: set[str] = set()
        for raw in (self.FRONTEND_URL, self.CORS_ORIGINS):
            for item in raw.split(","):
                cleaned = item.strip().rstrip("/")
                if cleaned:
                    origins.add(cleaned)
        if not self.is_production:
            origins.update({"http://localhost:5173", "http://127.0.0.1:5173"})
        return sorted(origins)

    @property
    def effective_jwt_secret(self) -> str:
        secret = self.JWT_SECRET.strip()
        if not secret or secret == _PLACEHOLDER_JWT_SECRET:
            if self.is_production:
                raise RuntimeError("A strong non-placeholder JWT_SECRET must be set in production.")
            if secret == _PLACEHOLDER_JWT_SECRET:
                logger.warning("JWT_SECRET is using the example placeholder; substituting an ephemeral random secret.")
            return self._ephemeral_jwt_secret
        return secret

    @property
    def upload_path(self) -> Path:
        p = Path(self.UPLOAD_DIR)
        return p if p.is_absolute() else BASE_DIR / p

    @property
    def chroma_path(self) -> Path:
        p = Path(self.CHROMA_DIR)
        return p if p.is_absolute() else BASE_DIR / p


@lru_cache
def get_settings() -> Settings:
    return Settings()
