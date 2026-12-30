"""STT provider interface."""
from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path

from services.stt.transcript import ChunkResult


class STTProvider(ABC):
    name: str
    has_timestamps = True

    @abstractmethod
    def available(self) -> bool: ...

    @abstractmethod
    async def transcribe(self, path: Path, language: str | None, duration: float) -> ChunkResult:
        """Transcribe one chunk; segment times are relative to the chunk."""
