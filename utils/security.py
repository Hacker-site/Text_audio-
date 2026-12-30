"""Filename hygiene, upload validation and rate limiting."""
from __future__ import annotations

import re
import time
import unicodedata
from collections import defaultdict, deque
from pathlib import PurePosixPath

AUDIO_EXTENSIONS = {
    ".mp3", ".wav", ".m4a", ".ogg", ".oga", ".opus", ".flac", ".aac", ".amr", ".wma",
    ".webm", ".mp4", ".3gp", ".aiff", ".aif", ".mka",
}


def extension_of(name: str | None) -> str:
    return PurePosixPath((name or "").replace("\\", "/")).suffix.lower()


def safe_filename(name: str | None, default: str = "file", max_length: int = 60) -> str:
    """For display and download names only; user names are never used to build server paths."""
    name = PurePosixPath((name or "").replace("\\", "/")).name
    stem = PurePosixPath(name).stem if name else ""
    stem = "".join(
        c if unicodedata.category(c)[0] in "LMN" or c in " _-" else "_" for c in stem
    )
    stem = re.sub(r"[_ ]{2,}", "_", stem).strip(" _-")[:max_length]
    return stem or default


def is_audio_upload(file_name: str | None, mime_type: str | None) -> bool:
    ext = extension_of(file_name)
    if ext:
        return ext in AUDIO_EXTENSIONS
    return (mime_type or "").startswith("audio/")


class RateLimiter:
    """Sliding-window limiter kept in memory."""

    def __init__(self, limit: int, window_seconds: float, clock=time.monotonic):
        self.limit, self.window, self.clock = limit, window_seconds, clock
        self._hits: dict[int, deque[float]] = defaultdict(deque)

    def allow(self, key: int) -> bool:
        now = self.clock()
        hits = self._hits[key]
        while hits and now - hits[0] >= self.window:
            hits.popleft()
        if len(hits) >= self.limit:
            return False
        hits.append(now)
        return True
