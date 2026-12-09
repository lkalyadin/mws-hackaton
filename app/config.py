"""Настройки приложения: env-файл, маршруты моделей."""

from __future__ import annotations

import os
import pathlib
import secrets
from dataclasses import dataclass

ROOT = pathlib.Path(__file__).resolve().parent.parent

DEFAULT_ENV_FILE = pathlib.Path.home() / ".config" / "mts-chat-bot.env"


@dataclass
class Settings:
    db_dsn: str
    session_secret: str
    go_key: str
    routes_path: pathlib.Path
    allowed_schemas: tuple[str, ...]
    ban_seconds: int


def _load_env_file(path: pathlib.Path) -> None:
    if not path.exists():
        return
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


def load_settings() -> Settings:
    _load_env_file(pathlib.Path(os.environ.get("MTS_ENV_FILE", str(DEFAULT_ENV_FILE))))
    allowed = os.environ.get("MTS_ALLOWED_SCHEMAS", "mts_demo_catalog")
    # Секреты никогда не хранятся в репозитории: боевые значения задаются
    # env-файлом на сервере. Если SESSION_SECRET не задан, используется
    # временный ключ процесса (сессии не переживают рестарт, но подпись
    # не подделать).
    session_secret = os.environ.get("SESSION_SECRET", "") or secrets.token_urlsafe(32)
    return Settings(
        db_dsn=os.environ.get("MTS_DB_DSN", "postgresql://appuser@127.0.0.1:5430/appdb"),
        session_secret=session_secret,
        go_key=os.environ.get("OPENCODE_GO_API_KEY", ""),
        routes_path=ROOT / "config" / "model_routes.yaml",
        allowed_schemas=tuple(s.strip() for s in allowed.split(",") if s.strip()),
        ban_seconds=int(os.environ.get("MTS_BAN_SECONDS", "30")),
    )


settings = load_settings()
