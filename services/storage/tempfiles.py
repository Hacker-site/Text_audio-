"""Per-job working directories with automatic cleanup."""
from __future__ import annotations

import re
import shutil
import time
from pathlib import Path

_JOB_ID = re.compile(r"^[a-f0-9]{8,32}$")


class JobStorage:
    def __init__(self, root: Path):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)

    def path(self, job_id: str) -> Path:
        if not _JOB_ID.match(job_id):
            raise ValueError("invalid job id")
        directory = self.root / job_id
        directory.mkdir(mode=0o700, exist_ok=True)
        return directory

    def remove(self, job_id: str) -> None:
        if _JOB_ID.match(job_id):
            shutil.rmtree(self.root / job_id, ignore_errors=True)

    def cleanup(self, keep: set[str], ttl_seconds: int) -> int:
        """Delete stale directories that no unfinished job owns."""
        removed = 0
        for entry in self.root.iterdir():
            if entry.name in keep or not entry.is_dir():
                continue
            if time.time() - entry.stat().st_mtime >= ttl_seconds:
                shutil.rmtree(entry, ignore_errors=True)
                removed += 1
        return removed
