"""Аутентификация: argon2-пароли и подписанная cookie-сессия."""

from __future__ import annotations

import base64
import hashlib
import hmac
import time

from argon2 import PasswordHasher
from fastapi import Request

from .config import settings
from . import db

_hasher = PasswordHasher()
COOKIE_NAME = "mts_session"
SESSION_TTL = 7 * 24 * 3600


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except Exception:
        return False


def _sign(payload: str) -> str:
    digest = hmac.new(settings.session_secret.encode(), payload.encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).decode().rstrip("=")


def make_cookie(employee_id: int) -> str:
    exp = int(time.time()) + SESSION_TTL
    payload = f"{employee_id}.{exp}"
    return f"{payload}.{_sign(payload)}"


def parse_cookie(value: str | None) -> int | None:
    if not value:
        return None
    parts = value.split(".")
    if len(parts) != 3:
        return None
    employee_id, exp, signature = parts
    if _sign(f"{employee_id}.{exp}") != signature:
        return None
    if int(exp) < time.time():
        return None
    try:
        return int(employee_id)
    except ValueError:
        return None


async def current_user(request: Request) -> dict | None:
    employee_id = parse_cookie(request.cookies.get(COOKIE_NAME))
    if employee_id is None:
        return None
    user = await db.fetch_one(
        """select e.id, e.login, e.full_name, e.active,
                  coalesce(array_agg(r.role) filter (where r.role is not null), '{}') as roles
           from mts_training.employees e
           left join mts_training.user_roles r on r.employee_id = e.id
           where e.id = %s and e.active
           group by e.id""",
        (employee_id,),
    )
    return user
