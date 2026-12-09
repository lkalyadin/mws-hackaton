#!/usr/bin/env python3
"""Применить SQL-миграции из migrations/ к appdb (через psql).

Пароль берётся из ~/.pgpass (libpq), DSN — из ~/.config/mts-chat-bot.env.
Миграции идемпотентны (IF NOT EXISTS / ON CONFLICT).
"""

from __future__ import annotations

import glob
import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent


def load_env() -> None:
    path = pathlib.Path.home() / ".config" / "mts-chat-bot.env"
    if not path.exists():
        return
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())


def main() -> int:
    load_env()
    dsn = os.environ.get("MTS_DB_DSN", "postgresql://appuser@127.0.0.1:5430/appdb")
    files = sorted(glob.glob(str(ROOT / "migrations" / "*.sql")))
    if not files:
        print("нет миграций", file=sys.stderr)
        return 1
    for path in files:
        print(f"→ {pathlib.Path(path).name}")
        result = subprocess.run(
            ["psql", "--set", "ON_ERROR_STOP=1", "-q", dsn, "-f", path],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            print(result.stdout)
            print(result.stderr, file=sys.stderr)
            return result.returncode
        if result.stdout.strip():
            print(result.stdout.strip())
    print("миграции применены")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
