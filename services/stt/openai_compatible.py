"""Whisper-style `/audio/transcriptions` API (Groq, OpenAI and compatible servers)."""
from __future__ import annotations

from pathlib import Path

import aiohttp

from services import http
from services.stt.base import STTProvider
from services.stt.transcript import ChunkResult, Segment


def _is_noise(segment: dict) -> bool:
    """Text Whisper invented over music or silence, judged by its own scores."""
    unsure = segment.get("no_speech_prob", 0) > 0.8 and segment.get("avg_logprob", 0) < -1.0
    looping = segment.get("compression_ratio", 0) > 3.0 and segment.get("avg_logprob", 0) < -1.0
    return unsure or looping


class OpenAICompatibleSTT(STTProvider):
    name = "openai"

    def __init__(self, api_key: str, base_url: str, model: str, timeout: float):
        self.api_key, self.base_url, self.model, self.timeout = api_key, base_url, model, timeout
        # Only Whisper models support verbose_json with segment timestamps.
        self.has_timestamps = "whisper" in model.lower()

    def available(self) -> bool:
        return bool(self.api_key)

    async def transcribe(self, path: Path, language: str | None, duration: float) -> ChunkResult:
        with path.open("rb") as handle:
            form = aiohttp.FormData()
            form.add_field("file", handle, filename=path.name, content_type="audio/flac")
            form.add_field("model", self.model)
            form.add_field("response_format", "verbose_json" if self.has_timestamps else "json")
            form.add_field("temperature", "0")
            if language:
                form.add_field("language", language)
            data = await http.post(f"{self.base_url}/audio/transcriptions", self.timeout, as_json=True,
                                   data=form, headers={"Authorization": f"Bearer {self.api_key}"})
        detected = data.get("language") or language or ""
        if data.get("segments"):
            segments = [Segment(float(s["start"]), float(s["end"]), s["text"].strip())
                        for s in data["segments"] if not _is_noise(s)]
            return ChunkResult(segments, detected, True)
        text = (data.get("text") or "").strip()
        return ChunkResult([Segment(0.0, duration, text)] if text else [], detected, False)
