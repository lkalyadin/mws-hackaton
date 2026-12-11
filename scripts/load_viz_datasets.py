#!/usr/bin/env python3
"""Загрузить учебные датасеты курса визуализации в схему demo_viz.

Источник — CSV из архива economist-datasets (World Bank / OWID / bank / car /
wholesale). Типы колонок выводятся по данным, пустые значения -> NULL.
Повторный запуск пересоздаёт таблицы.
"""

from __future__ import annotations

import csv
import pathlib
import re
import sys

import psycopg

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import settings  # noqa: E402

DATA_DIR = ROOT / "datasets" / "viz"
SCHEMA = "demo_viz"

# файлы без заголовка / с особенностями
SPECIAL_HEADERS = {
    "car_evaluation": ["buying", "maint", "doors", "persons", "lug_boot", "safety", "class_label"],
}
COLUMN_RENAMES = {"default": "default_flag"}


def sanitize(name: str) -> str:
    name = name.strip().lower().replace("\ufeff", "")
    name = re.sub(r"[^a-z0-9_]+", "_", name).strip("_")
    if not name or name[0].isdigit():
        name = "c_" + name
    return COLUMN_RENAMES.get(name, name)


def detect_delimiter(sample: str) -> str:
    return ";" if sample.count(";") > sample.count(",") else ","


def infer_type(values: list[str]) -> str:
    non_empty = [v for v in values if v not in ("", None)]
    if not non_empty:
        return "text"
    try:
        for v in non_empty:
            int(v)
        return "bigint"
    except ValueError:
        pass
    try:
        for v in non_empty:
            float(v)
        return "double precision"
    except ValueError:
        return "text"


def convert(value: str, sql_type: str):
    if value is None or value == "":
        return None
    if sql_type == "bigint":
        return int(value)
    if sql_type == "double precision":
        return float(value)
    return value


def load_table(conn: psycopg.Connection, path: pathlib.Path) -> tuple[str, int]:
    table = sanitize(path.stem)
    raw = path.read_text(encoding="utf-8-sig")
    sample = raw[:4096]
    delimiter = detect_delimiter(sample)

    reader = csv.reader(raw.splitlines(), delimiter=delimiter)
    rows = list(reader)
    if table in SPECIAL_HEADERS:
        header = SPECIAL_HEADERS[table]
        data = rows
    else:
        header = [sanitize(h) for h in rows[0]]
        data = rows[1:]

    columns = list(dict.fromkeys(header))
    if len(columns) != len(header):
        raise ValueError(f"{path.name}: дубли колонок {header}")
    width = len(header)
    data = [row for row in data if row and len(row) == width]

    types = [infer_type([row[i] for row in data[:2000]]) for i in range(width)]

    with conn.cursor() as cur:
        cur.execute(f"drop table if exists {SCHEMA}.{table}")
        cols = ", ".join(f'"{name}" {sql_type}' for name, sql_type in zip(columns, types))
        cur.execute(f"create table {SCHEMA}.{table} ({cols})")
        placeholders = ", ".join(["%s"] * width)
        cur.executemany(
            f'insert into {SCHEMA}.{table} values ({placeholders})',
            [tuple(convert(value, types[i]) for i, value in enumerate(row)) for row in data],
        )
    return table, len(data)


def main() -> int:
    if not DATA_DIR.exists():
        print(f"нет каталога {DATA_DIR}", file=sys.stderr)
        return 1
    files = sorted(DATA_DIR.glob("*.csv"))
    if not files:
        print("нет CSV", file=sys.stderr)
        return 1

    with psycopg.connect(settings.db_dsn, autocommit=True) as conn:
        conn.execute(f"create schema if not exists {SCHEMA}")
        total = 0
        for path in files:
            table, count = load_table(conn, path)
            total += count
            print(f"  {table:28s} {count:6d} строк")
    print(f"demo_viz готов: {len(files)} таблиц, {total} строк")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
