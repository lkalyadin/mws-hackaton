"""Пул соединений и мелкие помощники для SQL."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

_pool: AsyncConnectionPool | None = None


async def init_pool(dsn: str) -> None:
    global _pool
    _pool = AsyncConnectionPool(
        dsn,
        min_size=1,
        max_size=4,
        open=False,
        kwargs={"row_factory": dict_row, "autocommit": True},
    )
    await _pool.open()
    await _pool.wait()


async def close_pool() -> None:
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None


def pool() -> AsyncConnectionPool:
    if _pool is None:  # pragma: no cover - защита от раннего вызова
        raise RuntimeError("DB pool is not initialised")
    return _pool


async def fetch_all(query: str, params: tuple[Any, ...] = ()) -> list[dict]:
    async with pool().connection() as conn:
        cur = await conn.execute(query, params)
        return await cur.fetchall()


async def fetch_one(query: str, params: tuple[Any, ...] = ()) -> dict | None:
    async with pool().connection() as conn:
        cur = await conn.execute(query, params)
        return await cur.fetchone()


async def execute(query: str, params: tuple[Any, ...] = ()) -> None:
    async with pool().connection() as conn:
        await conn.execute(query, params)


@asynccontextmanager
async def transaction() -> AsyncIterator[Any]:
    """Транзакция (autocommit выключен внутри блока)."""
    async with pool().connection() as conn:
        async with conn.transaction():
            yield conn
