#!/usr/bin/env python3
"""Собрать учебную денормализацию demo_northwind_wide из demo_northwind.

Запускать после load_northwind.py. Повторный запуск пересоздаёт таблицы.
"""

from __future__ import annotations

import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
SQL_FILE = ROOT / "datasets" / "northwind" / "wide.sql"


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
    result = subprocess.run(
        ["psql", "--set", "ON_ERROR_STOP=1", "-q", dsn, "-f", str(SQL_FILE)],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        print(result.stderr, file=sys.stderr)
        return result.returncode
    counts = subprocess.run(
        ["psql", "-q", "-A", "-t", "-F", " | ", dsn, "-c",
         "select 'orders_flat', count(*)::int from demo_northwind_wide.orders_flat "
         "union all select 'orders_wide', count(*)::int from demo_northwind_wide.orders_wide"],
        capture_output=True, text=True,
    )
    print("demo_northwind_wide готов:")
    print(counts.stdout.strip())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
