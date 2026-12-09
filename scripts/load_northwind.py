#!/usr/bin/env python3
"""Загрузить Northwind в схему demo_northwind (appdb).

Northwind.sql — дамп без CREATE DATABASE и без квалификации схемы; поэтому
выполняем его в сессии psql с search_path=demo_northwind. Скрипт пересоздаёт
таблицы (в файле есть DROP TABLE IF EXISTS), повторный запуск безопасен.
"""

from __future__ import annotations

import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
SQL_FILE = ROOT / "datasets" / "northwind" / "northwind.sql"
SCHEMA = "demo_northwind"


def load_env() -> None:
    path = pathlib.Path.home() / ".config" / "mts-chat-bot.env"
    if not path.exists():
        return
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())


def run(args: list[str], env: dict | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, env=env)


def main() -> int:
    load_env()
    dsn = os.environ.get("MTS_DB_DSN", "postgresql://appuser@127.0.0.1:5430/appdb")
    if not SQL_FILE.exists():
        print(f"нет файла {SQL_FILE}", file=sys.stderr)
        return 1

    result = run(["psql", "--set", "ON_ERROR_STOP=1", "-q", dsn, "-c", f"create schema if not exists {SCHEMA};"])
    if result.returncode != 0:
        print(result.stderr, file=sys.stderr)
        return result.returncode

    env = dict(os.environ, PGOPTIONS=f"-c search_path={SCHEMA}")
    result = run(["psql", "--set", "ON_ERROR_STOP=1", "-q", dsn, "-f", str(SQL_FILE)], env=env)
    if result.returncode != 0:
        print(result.stderr, file=sys.stderr)
        return result.returncode

    tables = [
        "customers", "orders", "order_details", "products", "categories",
        "suppliers", "shippers", "employees", "territories", "region",
        "employee_territories", "us_states", "customer_demographics",
        "customer_customer_demo",
    ]
    query = " union all ".join(
        f"select '{name}' as table_name, count(*)::int as rows from {SCHEMA}.{name}" for name in tables
    )
    result = run([
        "psql", "-q", "-A", "-t", "-F", " | ", dsn,
        "-c", f"select table_name, rows from ({query}) t",
    ])
    if result.returncode != 0:
        print(result.stderr, file=sys.stderr)
        return result.returncode
    print(f"Northwind загружен в схему {SCHEMA}:")
    for line in result.stdout.strip().splitlines():
        print("  " + line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
