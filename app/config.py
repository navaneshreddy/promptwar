"""Configuration settings loaded from environment variables."""

from functools import lru_cache
import os
from pathlib import Path
from pydantic import BaseModel, Field


def _load_dotenv_if_present(dotenv_path: Path | None = None) -> None:
    """Load key=value pairs from .env without overriding existing process env vars."""
    target = dotenv_path or (Path(__file__).resolve().parent.parent / ".env")
    if not target.is_file():
        return
    try:
        for raw_line in target.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = val
    except OSError:
        pass


_load_dotenv_if_present()


class Settings(BaseModel):
    """Application settings sourced from environment variables."""

    app_name: str = "Lost & Found Detective"
    gemini_api_key: str = Field(default_factory=lambda: os.getenv("GEMINI_API_KEY", "").strip())
    gemini_model: str = Field(
        default_factory=lambda: os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
        or "gemini-3.5-flash-lite"
    )
    google_cloud_project: str | None = Field(
        default_factory=lambda: os.getenv("GOOGLE_CLOUD_PROJECT", "").strip() or None
    )
    firestore_collection_prefix: str = Field(
        default_factory=lambda: os.getenv("FIRESTORE_COLLECTION_PREFIX", "lfd_").strip() or "lfd_"
    )
    allowed_origins: list[str] = Field(
        default_factory=lambda: [
            origin.strip()
            for origin in os.getenv(
                "ALLOWED_ORIGINS",
                "http://localhost:8080,http://127.0.0.1:8080",
            ).split(",")
            if origin.strip()
        ]
    )
    port: int = Field(default_factory=lambda: int(os.getenv("PORT", "8080")))
    max_image_bytes: int = 2 * 1024 * 1024  # 2 MB
    max_image_dimension: int = 768
    prefilter_max_distance_km: float = 50.0
    prefilter_max_days: int = 30
    prefilter_max_candidates: int = 5
    ai_rate_limit_max: int = 30
    ai_rate_limit_window_sec: int = 60
    gemini_timeout_sec: float = 20.0
    gemini_max_retries: int = 1


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
