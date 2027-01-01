"""All queries used by the bot."""
from __future__ import annotations

import json
import time
import uuid
from dataclasses import asdict, dataclass, fields

from database.db import Database

USER_STATUSES = ("pending", "approved", "banned")


@dataclass
class Preferences:
    tts_lang: str = "auto"
    voice: str = ""          # empty = pick automatically from language and gender
    gender: str = "female"
    speed: int = 0           # percent, -50..100
    pitch: int = 0           # Hz-like steps, -20..20
    audio_format: str = "mp3"
    stt_lang: str = "auto"
    srt: bool = True
    style: str = "sweet"     # speaking style preset, or the user's own description
    lyrics: bool = False     # song mode: TXT with only the words, one line per phrase


def now() -> int:
    return int(time.time())


class Repo:
    def __init__(self, db: Database):
        self.db = db

    # ---- users -----------------------------------------------------------
    async def touch_user(self, user_id: int, username: str | None, name: str) -> dict:
        ts = now()
        await self.db.execute(
            "INSERT INTO users (id, username, name, created_at, last_seen) VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT (id) DO UPDATE SET username = excluded.username, name = excluded.name, "
            "last_seen = excluded.last_seen",
            user_id, username, name, ts, ts)
        return await self.get_user(user_id)

    async def get_user(self, user_id: int) -> dict | None:
        return await self.db.fetchone("SELECT * FROM users WHERE id = ?", user_id)

    async def set_status(self, user_id: int, status: str) -> None:
        """Create or update a user (admins may approve someone before they ever write)."""
        if status not in USER_STATUSES:
            raise ValueError(status)
        ts = now()
        await self.db.execute(
            "INSERT INTO users (id, status, created_at, last_seen) VALUES (?, ?, ?, ?) "
            "ON CONFLICT (id) DO UPDATE SET status = excluded.status",
            user_id, status, ts, 0)

    async def list_users(self, limit: int = 20, offset: int = 0) -> list[dict]:
        return await self.db.fetchall(
            "SELECT * FROM users ORDER BY created_at DESC, id LIMIT ? OFFSET ?", limit, offset)

    async def broadcast_targets(self) -> list[int]:
        rows = await self.db.fetchall("SELECT id FROM users WHERE status <> 'banned' AND last_seen > 0")
        return [r["id"] for r in rows]

    async def stats(self) -> dict:
        ts = now()
        row = await self.db.fetchone(
            "SELECT COUNT(*) AS total, "
            "COALESCE(SUM(CASE WHEN status = 'approved' THEN 1 ELSE 0 END), 0) AS approved, "
            "COALESCE(SUM(CASE WHEN status = 'banned' THEN 1 ELSE 0 END), 0) AS banned, "
            "COALESCE(SUM(CASE WHEN status = 'pending' THEN 1 ELSE 0 END), 0) AS pending, "
            "COALESCE(SUM(CASE WHEN last_seen >= ? THEN 1 ELSE 0 END), 0) AS active_day, "
            "COALESCE(SUM(CASE WHEN last_seen >= ? THEN 1 ELSE 0 END), 0) AS active_week, "
            "COALESCE(SUM(jobs_count), 0) AS jobs FROM users",
            ts - 86400, ts - 7 * 86400)
        return {k: int(v) for k, v in row.items()}

    # ---- global settings -------------------------------------------------
    async def get_setting(self, key: str, default: str) -> str:
        row = await self.db.fetchone("SELECT value FROM app_settings WHERE key = ?", key)
        return row["value"] if row else default

    async def set_setting(self, key: str, value: str) -> None:
        await self.db.execute(
            "INSERT INTO app_settings (key, value) VALUES (?, ?) "
            "ON CONFLICT (key) DO UPDATE SET value = excluded.value", key, value)

    # ---- preferences -----------------------------------------------------
    async def get_prefs(self, user_id: int) -> Preferences:
        row = await self.db.fetchone("SELECT data FROM preferences WHERE user_id = ?", user_id)
        if not row:
            return Preferences()
        known = {f.name for f in fields(Preferences)}
        return Preferences(**{k: v for k, v in json.loads(row["data"]).items() if k in known})

    async def save_prefs(self, user_id: int, prefs: Preferences) -> None:
        await self.db.execute(
            "INSERT INTO preferences (user_id, data) VALUES (?, ?) "
            "ON CONFLICT (user_id) DO UPDATE SET data = excluded.data",
            user_id, json.dumps(asdict(prefs)))

    # ---- jobs ------------------------------------------------------------
    async def create_job(self, user_id: int, chat_id: int, kind: str, payload: dict,
                         job_id: str | None = None) -> str:
        job_id = job_id or uuid.uuid4().hex[:16]
        ts = now()
        await self.db.execute(
            "INSERT INTO jobs (id, user_id, chat_id, kind, status, payload, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, 'queued', ?, ?, ?)",
            job_id, user_id, chat_id, kind, json.dumps(payload), ts, ts)
        await self.db.execute("UPDATE users SET jobs_count = jobs_count + 1 WHERE id = ?", user_id)
        return job_id

    async def get_job(self, job_id: str) -> dict | None:
        row = await self.db.fetchone("SELECT * FROM jobs WHERE id = ?", job_id)
        if row:
            row["payload"] = json.loads(row["payload"])
        return row

    async def set_job(self, job_id: str, status: str, error: str | None = None) -> None:
        await self.db.execute(
            "UPDATE jobs SET status = ?, error = ?, updated_at = ? WHERE id = ?",
            status, error, now(), job_id)

    async def update_payload(self, job_id: str, payload: dict) -> None:
        await self.db.execute("UPDATE jobs SET payload = ? WHERE id = ?", json.dumps(payload), job_id)

    async def start_job(self, job_id: str) -> int:
        await self.db.execute(
            "UPDATE jobs SET status = 'running', attempts = attempts + 1, updated_at = ? WHERE id = ?",
            now(), job_id)
        row = await self.db.fetchone("SELECT attempts FROM jobs WHERE id = ?", job_id)
        return int(row["attempts"])

    async def unfinished_jobs(self) -> list[str]:
        rows = await self.db.fetchall(
            "SELECT id FROM jobs WHERE status IN ('queued', 'running') ORDER BY created_at")
        return [r["id"] for r in rows]

    async def active_job_count(self, user_id: int | None = None) -> int:
        sql = "SELECT COUNT(*) AS n FROM jobs WHERE status IN ('queued', 'running')"
        args: tuple = ()
        if user_id is not None:
            sql, args = sql + " AND user_id = ?", (user_id,)
        return int((await self.db.fetchone(sql, *args))["n"])

    async def purge_old_jobs(self, older_than_seconds: int) -> None:
        await self.db.execute(
            "DELETE FROM jobs WHERE status NOT IN ('queued', 'running') AND updated_at < ?",
            now() - older_than_seconds)

    # ---- generated files ("My Files") ------------------------------------
    async def add_file(self, user_id: int, name: str, file_id: str) -> None:
        await self.db.execute(
            "INSERT INTO files (id, user_id, name, file_id, created_at) VALUES (?, ?, ?, ?, ?)",
            uuid.uuid4().hex[:16], user_id, name, file_id, now())

    async def list_files(self, user_id: int, limit: int = 10) -> list[dict]:
        return await self.db.fetchall(
            "SELECT * FROM files WHERE user_id = ? ORDER BY created_at DESC, id LIMIT ?", user_id, limit)

    async def get_file(self, user_id: int, record_id: str) -> dict | None:
        return await self.db.fetchone(
            "SELECT * FROM files WHERE user_id = ? AND id = ?", user_id, record_id)

    async def clear_files(self, user_id: int) -> None:
        await self.db.execute("DELETE FROM files WHERE user_id = ?", user_id)
