#!/usr/bin/env python3
"""Демо-пользователи: admin (с паролем) и student (без пароля).

Навыки и продукты публикуются отдельно: scripts/publish_skills.py.
Назначения создаются автоматически при входе сотрудника.

Пароль admin генерируется и пишется в ~/tmp/mts-chat-bot/demo-credentials.txt
(600); в stdout пароли не печатаются. Переопределить: MTS_DEMO_PASSWORD.
"""

from __future__ import annotations

import os
import pathlib
import secrets
import sys

import psycopg

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.auth import hash_password  # noqa: E402
from app.config import settings  # noqa: E402

CRED_FILE = pathlib.Path.home() / "tmp" / "mts-chat-bot" / "demo-credentials.txt"


def connect() -> psycopg.Connection:
    return psycopg.connect(settings.db_dsn, autocommit=True)


def ensure_employee(
    conn: psycopg.Connection, login: str, full_name: str, roles: list[str], password: str | None
) -> int:
    row = conn.execute(
        "select id from mts_training.employees where login = %s", (login,)
    ).fetchone()
    if row:
        employee_id = row[0]
        if password:  # обновляем пароль, только если его передали явно
            conn.execute(
                "update mts_training.employees set password_hash = %s where id = %s",
                (hash_password(password), employee_id),
            )
    else:
        employee_id = conn.execute(
            """insert into mts_training.employees (login, full_name, password_hash)
               values (%s, %s, %s) returning id""",
            (login, full_name, hash_password(password) if password else None),
        ).fetchone()[0]
    for role in roles:
        conn.execute(
            """insert into mts_training.user_roles (employee_id, role) values (%s, %s)
               on conflict do nothing""",
            (employee_id, role),
        )
    return employee_id


def main() -> int:
    override = os.environ.get("MTS_DEMO_PASSWORD")
    admin_password = override or secrets.token_urlsafe(9)

    with connect() as conn:
        ensure_employee(
            conn, "admin", "Администратор тренажёра",
            ["learner", "training_admin", "transcript_reviewer"], admin_password,
        )
        ensure_employee(conn, "student", "Тестовый сотрудник", ["learner"], None)

    CRED_FILE.parent.mkdir(parents=True, exist_ok=True)
    CRED_FILE.write_text(
        "Демо-доступы MTS Chat Bot MVP\n"
        "admin / %s   (пароль; training_admin + transcript_reviewer)\n"
        "остальные сотрудники входят по одному логину, без пароля\n" % admin_password
    )
    CRED_FILE.chmod(0o600)
    print(f"пароль admin записан в {CRED_FILE}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
