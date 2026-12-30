"""Keep the SQLite database in a PRIVATE GitHub repository.

For hosts that wipe the disk on restart (Render free): the database is restored at
startup, uploaded when it changed, and uploaded once more at shutdown.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import logging
import sqlite3
from pathlib import Path

import aiohttp

log = logging.getLogger(__name__)
FILE_NAME = "bot.db"


class BackupError(RuntimeError):
    pass


def _blob_sha(data: bytes) -> str:
    """The id Git gives a file, so unchanged data is never committed again."""
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def _snapshot(db_path: Path) -> bytes:
    """A consistent copy, safe while the bot is writing."""
    copy = db_path.with_suffix(".snapshot")
    source, target = sqlite3.connect(db_path), sqlite3.connect(copy)
    try:
        source.backup(target)
        target.execute("PRAGMA journal_mode=DELETE")
    finally:
        source.close()
        target.close()
    data = copy.read_bytes()
    copy.unlink()
    return data


class GitHubBackup:
    def __init__(self, repo: str, token: str, db_path: Path, api: str = "https://api.github.com"):
        self.repo, self.db_path, self.api = repo, db_path, api.rstrip("/")
        self._headers = {"Authorization": f"Bearer {token}", "X-GitHub-Api-Version": "2022-11-28"}
        self._lock = asyncio.Lock()
        self._last_sha = ""

    async def _request(self, method: str, path: str, accept="application/vnd.github+json", **kwargs):
        headers = {**self._headers, "Accept": accept}
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as session:
                async with session.request(method, f"{self.api}/repos/{self.repo}{path}",
                                           headers=headers, **kwargs) as response:
                    return response.status, await response.read()
        except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
            raise BackupError(f"cannot reach GitHub: {type(exc).__name__}") from exc

    async def check_repository(self) -> None:
        import json
        status, body = await self._request("GET", "")
        if status != 200:
            raise BackupError(f"cannot open {self.repo} (HTTP {status}): check GITHUB_BACKUP_REPO and the token")
        if not json.loads(body).get("private"):
            raise BackupError(f"{self.repo} is PUBLIC. User data is only stored in a private repository.")

    async def restore(self) -> bool:
        """Download the database if there is no local one. Errors stop startup,
        so an empty database never overwrites a good backup."""
        await self.check_repository()
        if self.db_path.exists():
            return False
        status, data = await self._request("GET", f"/contents/{FILE_NAME}", "application/vnd.github.raw+json")
        if status == 404:
            return False
        if status != 200:
            raise BackupError(f"download failed (HTTP {status})")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.db_path.with_suffix(".restore")
        temp.write_bytes(data)
        temp.replace(self.db_path)
        self._last_sha = _blob_sha(data)
        return True

    async def upload(self) -> bool:
        """Commit the database if it changed. Returns True when a commit was made."""
        import json
        async with self._lock:
            data = await asyncio.to_thread(_snapshot, self.db_path)
            sha = _blob_sha(data)
            if sha == self._last_sha:
                return False
            body = {"message": "Database backup", "content": base64.b64encode(data).decode()}
            status, current = await self._request("GET", f"/contents/{FILE_NAME}",
                                                  "application/vnd.github.object+json")
            if status == 200:
                body["sha"] = json.loads(current)["sha"]
            elif status != 404:
                raise BackupError(f"lookup failed (HTTP {status})")
            status, _ = await self._request("PUT", f"/contents/{FILE_NAME}", json=body)
            if status not in (200, 201):
                raise BackupError(f"upload failed (HTTP {status}): the token needs Contents read and write")
            self._last_sha = sha
            return True

    async def run(self, interval: int) -> None:
        while True:
            await asyncio.sleep(interval)
            try:
                await self.upload()
            except Exception:
                log.exception("database backup failed, will retry")
