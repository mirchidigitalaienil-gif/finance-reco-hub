"""Settings from environment variables (and api/.env when present)."""

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

API_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        os.environ.setdefault(name.strip(), value.strip())


@dataclass(frozen=True)
class Settings:
    database_url: str
    data_dir: Path
    secret_key: str
    web_origin: str
    max_upload_mb: int = 100
    production: bool = False  # APP_ENV=production: no API docs page, no dev users
    cookie_secure: bool = False  # send the login cookie over HTTPS only (set when served over HTTPS)


@lru_cache
def get_settings() -> Settings:
    _load_dotenv(API_DIR / ".env")
    secret = os.environ.get("SECRET_KEY", "")
    if len(secret) < 32 or secret.startswith("replace-with"):
        raise RuntimeError("SECRET_KEY must be set to a random value of at least 32 characters (see api/.env.example)")
    return Settings(
        database_url=os.environ.get("DATABASE_URL", "postgresql+psycopg:///reco_hub"),
        data_dir=Path(os.environ.get("DATA_DIR", "~/ENIL-Data/reco-hub-store")).expanduser(),
        secret_key=secret,
        web_origin=os.environ.get("WEB_ORIGIN", "http://localhost:5173"),
        production=os.environ.get("APP_ENV", "development").lower() == "production",
        cookie_secure=os.environ.get("COOKIE_SECURE", "").lower() in ("1", "true", "yes"),
    )
