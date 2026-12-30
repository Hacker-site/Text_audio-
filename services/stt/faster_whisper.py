"""Local transcription with faster-whisper (optional dependency, no API key)."""
from __future__ import annotations

import asyncio
import importlib.util
import threading
from pathlib import Path

from services.stt.base import STTProvider
from services.stt.transcript import ChunkResult, Segment
from utils.errors import PermanentProviderError, ProviderError


class FasterWhisperSTT(STTProvider):
    name = "faster_whisper"

    def __init__(self, model: str, device: str, compute_type: str):
        self.model_name, self.device, self.compute_type = model, device, compute_type
        self._model = None
        self._lock = threading.Lock()   # one transcription at a time keeps memory bounded

    def available(self) -> bool:
        return importlib.util.find_spec("faster_whisper") is not None

    def _run(self, path: str, language: str | None, stop: threading.Event) -> ChunkResult:
        with self._lock:
            if stop.is_set():
                return ChunkResult([])
            if self._model is None:
                from faster_whisper import WhisperModel
                self._model = WhisperModel(self.model_name, device=self.device,
                                           compute_type=self.compute_type)
            generator, info = self._model.transcribe(path, language=language, vad_filter=True, beam_size=5)
            segments = []
            for seg in generator:   # lazy: stopping here stops the CPU work
                if stop.is_set():
                    break
                segments.append(Segment(seg.start, seg.end, seg.text.strip()))
            return ChunkResult(segments, info.language or "")

    async def transcribe(self, path: Path, language: str | None, duration: float) -> ChunkResult:
        if not self.available():
            raise PermanentProviderError(detail="faster-whisper is not installed")
        stop = threading.Event()
        try:
            return await asyncio.to_thread(self._run, str(path), language, stop)
        except asyncio.CancelledError:
            stop.set()
            raise
        except (OSError, MemoryError) as exc:
            raise ProviderError("api_failure", f"whisper: {exc}") from exc
        except Exception as exc:
            raise PermanentProviderError("api_failure", f"whisper: {type(exc).__name__}: {exc}") from exc
