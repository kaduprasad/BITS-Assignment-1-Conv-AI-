"""Runtime configuration read from environment variables or an optional .env file."""
from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = PACKAGE_DIR.parent.parent
DATA_DIR = PACKAGE_DIR / "data"


def _load_dotenv(path: Path) -> None:
    """Minimal .env loader so no extra dependency is needed. Real env vars win."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


@dataclass(frozen=True)
class Settings:
    db_path: Path
    export_dir: Path
    duplicate_radius_km: float = 1.0
    duplicate_window_hours: float = 2.0
    accept_threshold: float = 0.70
    max_travel_kmh: float = 60.0
    max_message_chars: int = 500
    host: str = "127.0.0.1"
    port: int = 8042
    fixed_today: date | None = None  # pins "today" so demo transcripts are reproducible


def get_settings(**overrides) -> Settings:
    _load_dotenv(PROJECT_ROOT / ".env")
    values = dict(
        db_path=Path(os.getenv("PHV_DB_PATH", str(PROJECT_ROOT / "pollicheck.db"))),
        export_dir=Path(os.getenv("PHV_EXPORT_DIR", str(PROJECT_ROOT / "exports"))),
        duplicate_radius_km=float(os.getenv("PHV_DUPLICATE_RADIUS_KM", "1.0")),
        duplicate_window_hours=float(os.getenv("PHV_DUPLICATE_WINDOW_HOURS", "2.0")),
        accept_threshold=float(os.getenv("PHV_ACCEPT_THRESHOLD", "0.70")),
        max_travel_kmh=float(os.getenv("PHV_MAX_TRAVEL_KMH", "60")),
        max_message_chars=int(os.getenv("PHV_MAX_MESSAGE_CHARS", "500")),
        host=os.getenv("PHV_HOST", "127.0.0.1"),
        port=int(os.getenv("PHV_PORT", "8042")),
        fixed_today=date.fromisoformat(os.environ["PHV_TODAY"]) if os.getenv("PHV_TODAY") else None,
    )
    values.update(overrides)
    return Settings(**values)
