"""Settings from environment variables. Values are read on each call so tests can change them."""
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).parents[1] / ".env")


def get(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def allowed_origins() -> list[str]:
    value = get("ALLOWED_ORIGINS", "http://localhost:5173")
    origins = [o.strip().rstrip("/") for o in value.split(",") if o.strip()]
    if "*" in origins:
        raise RuntimeError("ALLOWED_ORIGINS must list exact origins, not '*'.")
    return origins
