"""Small async database layer: SQLite by default, PostgreSQL with DATABASE_URL.

SQL is written once with '?' placeholders and translated for PostgreSQL.
"""
from __future__ import annotations

import asyncio
import itertools
import re
from pathlib import Path

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS users (
        id BIGINT PRIMARY KEY, username TEXT, name TEXT, status TEXT NOT NULL DEFAULT 'pending',
        created_at BIGINT NOT NULL, last_seen BIGINT NOT NULL, jobs_count BIGINT NOT NULL DEFAULT 0)""",
    "CREATE TABLE IF NOT EXISTS app_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS preferences (user_id BIGINT PRIMARY KEY, data TEXT NOT NULL)",
    """CREATE TABLE IF NOT EXISTS jobs (
        id TEXT PRIMARY KEY, user_id BIGINT NOT NULL, chat_id BIGINT NOT NULL, kind TEXT NOT NULL,
        status TEXT NOT NULL, payload TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
        error TEXT, created_at BIGINT NOT NULL, updated_at BIGINT NOT NULL)""",
    "CREATE INDEX IF NOT EXISTS jobs_status ON jobs (status, created_at)",
    """CREATE TABLE IF NOT EXISTS files (
        id TEXT PRIMARY KEY, user_id BIGINT NOT NULL, name TEXT NOT NULL,
        file_id TEXT NOT NULL, created_at BIGINT NOT NULL)""",
    "CREATE INDEX IF NOT EXISTS files_user ON files (user_id, created_at)",
)


def to_postgres(sql: str) -> str:
    counter = itertools.count(1)
    return re.sub(r"\?", lambda _: f"${next(counter)}", sql)


class Database:
    def __init__(self, url: str):
        self.url = url
        self.is_postgres = url.startswith(("postgres://", "postgresql://"))
        self._conn = None
        self._pool = None
        self._lock = asyncio.Lock()

    async def connect(self) -> None:
        if self.is_postgres:
            import asyncpg
            self._pool = await asyncpg.create_pool(self.url, min_size=1, max_size=5)
        else:
            import aiosqlite
            path = self.url.removeprefix("sqlite:///")
            if path != ":memory:":
                Path(path).parent.mkdir(parents=True, exist_ok=True)
            self._conn = await aiosqlite.connect(path)
            self._conn.row_factory = aiosqlite.Row
            await self._conn.execute("PRAGMA journal_mode=WAL")
        for statement in SCHEMA:
            await self.execute(statement)

    async def close(self) -> None:
        if self._pool:
            await self._pool.close()
        if self._conn:
            await self._conn.close()

    async def execute(self, sql: str, *args) -> int:
        """Run a write statement and return the number of affected rows."""
        if self._pool:
            result = await self._pool.execute(to_postgres(sql), *args)
            tail = result.split()[-1]
            return int(tail) if tail.isdigit() else 0
        async with self._lock:
            cursor = await self._conn.execute(sql, args)
            await self._conn.commit()
            return cursor.rowcount

    async def fetchall(self, sql: str, *args) -> list[dict]:
        if self._pool:
            return [dict(r) for r in await self._pool.fetch(to_postgres(sql), *args)]
        async with self._lock:
            cursor = await self._conn.execute(sql, args)
            return [dict(r) for r in await cursor.fetchall()]

    async def fetchone(self, sql: str, *args) -> dict | None:
        rows = await self.fetchall(sql, *args)
        return rows[0] if rows else None
