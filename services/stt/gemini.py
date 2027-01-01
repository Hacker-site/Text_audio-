"""Song lyrics with a Gemini audio model (better than Whisper for singing over music).

Uses GEMINI_API_KEY. Free-tier quotas are small and Google may use free-tier content.
"""
from __future__ import annotations

import asyncio
import base64
import time
from pathlib import Path

from services import http
from services.stt.base import STTProvider
from services.stt.transcript import ChunkResult, Segment
from utils.errors import PermanentProviderError

PROMPT = (
    "The person who uploaded this audio wants the words that are sung, rapped or spoken in it. "
    "Listen carefully and write them exactly as heard, from the first second to the last, including "
    "every repeated chorus. Keep the original language and dialect (for example Hindi, Bhojpuri or English) "
    "in its own script. Never translate, summarise or turn dialect into standard language. "
    "Write one sung line per line and leave a blank line between verses. Do not add titles, labels, "
    "timestamps or comments. Do not invent lines that are not in the audio. "
    "If there are no words at all, reply only with [NONE]."
)


def parse_lines(text: str) -> list[Segment]:
    """One segment per line. Artificial times only mark where verses break."""
    segments: list[Segment] = []
    clock = 0.0
    for line in text.replace("```", "").splitlines():
        line = line.strip()
        if not line:
            clock += 3.0 if segments else 0.0
        elif line != "[NONE]":
            segments.append(Segment(clock, clock + 0.1, line))
            clock += 0.1
    return segments


class GeminiSTT(STTProvider):
    name = "gemini"
    has_timestamps = False
    chunk_seconds = 300   # about one song per request, to save the daily quota
    url = "https://generativelanguage.googleapis.com/v1beta/interactions"

    def __init__(self, api_key: str, model: str, timeout: float):
        self.api_key, self.timeout = api_key, timeout
        self.models = [m.strip() for m in model.split(",") if m.strip()]
        self._blocked: dict[str, float] = {}

    def _usable(self) -> list[str]:
        return [m for m in self.models if time.monotonic() >= self._blocked.get(m, 0)]

    def available(self) -> bool:
        return bool(self.api_key and self._usable())

    async def transcribe(self, path: Path, language: str | None, duration: float) -> ChunkResult:
        audio = base64.b64encode(await asyncio.to_thread(path.read_bytes)).decode()
        prompt = PROMPT + (f" The user says the language code is '{language}'." if language else "")
        error = PermanentProviderError("quota", "gemini quota is used up")
        for model in self._usable():
            body = {"model": model, "input": [
                {"type": "text", "text": prompt},
                {"type": "audio", "data": audio, "mime_type": "audio/flac"}]}
            try:
                data = await http.post(self.url, self.timeout, as_json=True, json=body,
                                       headers={"x-goog-api-key": self.api_key})
            except PermanentProviderError as exc:
                if exc.code != "quota":
                    raise
                self._blocked[model] = time.monotonic() + max(exc.retry_after, 3600)
                error = exc
                continue
            text = "".join(item.get("text", "") for step in data.get("steps", [])
                           if step.get("type") == "model_output"
                           for item in step.get("content") or [] if item.get("type") == "text")
            if not text.strip():   # e.g. the model declined: let the backup engine try
                raise PermanentProviderError("api_failure", "gemini returned no text")
            return ChunkResult(parse_lines(text), language or "", False)
        raise error
