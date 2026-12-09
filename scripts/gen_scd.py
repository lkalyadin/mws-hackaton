#!/usr/bin/env python3
"""Сгенерировать учебный SCD-контур (схема demo_scd).

Данные детерминированные (без случайности):
  * stg_customers_day — 7 «дневных снимков» клиентов Northwind на даты,
    охватывающие период заказов (1996–1998); у части клиентов меняются
    город/адрес; один снимок приходит «задним числом» (loaded_at позже
    следующего дня — кейс backfill);
  * orders — факты (order_id, customer_id, order_date) для задач
    «найти версию клиента на момент заказа».

Повторный запуск пересоздаёт таблицы.
"""

from __future__ import annotations

import datetime as dt
import os
import pathlib
import sys

import psycopg

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import settings  # noqa: E402

SNAPSHOT_DAYS = [
    dt.date(1996, 7, 15),
    dt.date(1996, 10, 1),
    dt.date(1997, 1, 15),
    dt.date(1997, 5, 1),
    dt.date(1997, 9, 15),
    dt.date(1998, 1, 15),
    dt.date(1998, 5, 1),
]
# Порядок загрузки: снимки приходят по очереди, но снимок №3 (1997-05-01)
# загружен ПОСЛЕ №5 и №6 — «поздний» снимок.
LOAD_ORDER = [0, 1, 2, 4, 5, 6, 3]
BASE_LOADED_AT = dt.datetime(1998, 6, 1, 6, 0, 0, tzinfo=dt.timezone.utc)


def customer_changes(conn: psycopg.Connection) -> dict[str, dict[int, dict[str, str]]]:
    """Какие клиенты, в какой снимок и что меняют. Детерминированно."""
    rows = conn.execute(
        "select customer_id, company_name, contact_name, city, address, phone "
        "from demo_northwind.customers order by customer_id"
    ).fetchall()
    changes: dict[str, dict[int, dict[str, str]]] = {}
    for row in rows:
        customer_id = row[0]
        numeric = sum(ord(ch) for ch in str(customer_id))
        if numeric % 8 != 1:  # ~11 клиентов из 91 меняют адрес
            continue
        day_index = 2 + ((numeric // 8) % 4)   # меняются в снимках 2..5
        suffix = str(numeric % 90 + 10)
        changes[customer_id] = {
            day_index: {
                "city": f"New {row[3]}",
                "address": f"{row[4].split(',')[0].strip()} St. {suffix}, office 2",
            }
        }
    return changes


def main() -> int:
    with psycopg.connect(settings.db_dsn, autocommit=True) as conn:
        conn.execute("create schema if not exists demo_scd")
        conn.execute("drop table if exists demo_scd.stg_customers_day")
        conn.execute("drop table if exists demo_scd.orders")
        conn.execute(
            """create table demo_scd.stg_customers_day (
                 snapshot_date date not null,
                 loaded_at     timestamptz not null,
                 customer_id   text not null,
                 company_name  text not null,
                 contact_name  text,
                 city          text,
                 address       text,
                 phone         text
               )"""
        )
        conn.execute(
            """create table demo_scd.orders (
                 order_id    integer primary key,
                 customer_id text not null,
                 order_date  date not null
               )"""
        )

        customers = conn.execute(
            "select customer_id, company_name, contact_name, city, address, phone "
            "from demo_northwind.customers order by customer_id"
        ).fetchall()
        changes = customer_changes(conn)

        # Содержимое снимков считаем ПО ДАТАМ (историческая корректность),
        # а loaded_at расставляем по порядку загрузки (снимок №3 приходит позже).
        base_state = {
            row[0]: dict(zip(("company_name", "contact_name", "city", "address", "phone"), row[1:]))
            for row in customers
        }
        content: dict[int, dict[str, dict]] = {}
        state = {key: dict(value) for key, value in base_state.items()}
        for day_index, _day in enumerate(SNAPSHOT_DAYS):
            for customer_id, change in changes.items():
                day_change = change.get(day_index)
                if day_change:
                    state[customer_id].update(day_change)
            content[day_index] = {key: dict(value) for key, value in state.items()}

        rows: list[tuple] = []
        for load_position, day_index in enumerate(LOAD_ORDER):
            day = SNAPSHOT_DAYS[day_index]
            loaded_at = BASE_LOADED_AT + dt.timedelta(days=load_position)
            for customer in customers:
                customer_id = customer[0]
                current = content[day_index][customer_id]
                rows.append((
                    day, loaded_at, customer_id, current["company_name"],
                    current["contact_name"], current["city"], current["address"], current["phone"],
                ))
        conn.cursor().executemany(
            "insert into demo_scd.stg_customers_day values (%s,%s,%s,%s,%s,%s,%s,%s)",
            rows,
        )

        conn.execute(
            """insert into demo_scd.orders (order_id, customer_id, order_date)
               select o.order_id, o.customer_id, o.order_date
               from demo_northwind.orders o"""
        )

        snapshots = conn.execute("select count(*) from demo_scd.stg_customers_day").fetchone()[0]
        orders = conn.execute("select count(*) from demo_scd.orders").fetchone()[0]
        changed = conn.execute(
            "select count(distinct customer_id) from demo_scd.stg_customers_day s1 "
            "where exists (select 1 from demo_scd.stg_customers_day s2 "
            "  where s2.customer_id = s1.customer_id and s2.city <> s1.city)"
        ).fetchone()[0]
        print(f"demo_scd готов: снимков {snapshots} ({len(SNAPSHOT_DAYS)} дат × {len(customers)} клиентов), "
              f"фактов {orders}, клиентов с изменениями {changed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
