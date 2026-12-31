"""Google Gemini TTS: expressive speech that follows the emotion of the text.

Uses the Interactions API with GEMINI_API_KEY. The free tier has small quotas and
Google may use free-tier content to improve its products.
"""
from __future__ import annotations

import base64
import logging
import time
from pathlib import Path

from services import http
from services.tts.base import TTSProvider, Voice, VoiceOptions
from utils.errors import PermanentProviderError, ProviderError

log = logging.getLogger(__name__)

# (voice, gender, label). The first of each gender is the default.
_VOICES = [
    ("Sulafat", "female", "Sulafat - मीठी, गर्मजोशी"),
    ("Achernar", "female", "Achernar - नरम, कोमल"),
    ("Vindemiatrix", "female", "Vindemiatrix - सौम्य"),
    ("Leda", "female", "Leda - जवान"),
    ("Aoede", "female", "Aoede - हल्की, खुशनुमा"),
    ("Achird", "male", "Achird - दोस्ताना"),
    ("Algieba", "male", "Algieba - मुलायम"),
    ("Umbriel", "male", "Umbriel - आरामदायक"),
    ("Puck", "male", "Puck - जोशीली"),
    ("Charon", "male", "Charon - समाचार जैसी"),
]

STYLE = ("Speak in a sweet, soft, warm and affectionate voice, like a real, kind person talking to someone "
         "they care about, never like a machine or a news reader. Understand the meaning of the text and "
         "let the matching emotion come through naturally: joy, sadness, anger, fear, surprise, love or "
         "calm. Use natural pauses and breathing. Do not overact.")


def _pace(speed: int) -> str:
    if speed >= 30:
        return " Speak much faster than usual."
    if speed > 0:
        return " Speak a little faster than usual."
    if speed <= -30:
        return " Speak much slower than usual."
    if speed < 0:
        return " Speak a little slower than usual."
    return ""


def _extract_audio(data: dict) -> str:
    found = (data.get("output_audio") or {}).get("data", "")
    for step in data.get("steps", []):
        for item in step.get("content", []) or []:
            if item.get("type") == "audio" and item.get("data"):
                found = item["data"]
    return found


class GeminiTTS(TTSProvider):
    name = "gemini"
    max_chars = 3000
    supports_pitch = False
    multilingual = True
    url = "https://generativelanguage.googleapis.com/v1beta/interactions"

    def __init__(self, api_key: str, model: str, timeout: float):
        self.api_key, self.timeout = api_key, timeout
        # Each model has its own quota, so several can be listed (comma-separated).
        self.models = [m.strip() for m in model.split(",") if m.strip()]
        self._blocked: dict[str, float] = {}   # model -> time its quota returns

    def _usable(self) -> list[str]:
        return [m for m in self.models if time.monotonic() >= self._blocked.get(m, 0)]

    def available(self) -> bool:
        return bool(self.api_key and self._usable())

    def voices(self, lang: str) -> list[Voice]:
        return [Voice(v, lang, g, label) for v, g, label in _VOICES]

    async def synthesize(self, text: str, options: VoiceOptions, target: Path) -> None:
        body = {
            "input": [{"type": "user_input", "content": [{
                "type": "text", "text": text,
                "annotations": [{"type": "speech_metadata", "style": STYLE + _pace(options.speed)}]}]}],
            "response_format": {"type": "audio"},
            "generation_config": {"speech_config": [{"voice": options.voice.id}]},
        }
        data = await self._request(body)
        audio = _extract_audio(data)
        if not audio:
            raise ProviderError("api_failure", "gemini returned no audio")
        target.write_bytes(base64.b64decode(audio))

    async def _request(self, body: dict) -> dict:
        error = PermanentProviderError("quota", "gemini daily quota is used up")
        for model in self._usable():
            try:
                return await http.post(self.url, self.timeout, as_json=True, json={**body, "model": model},
                                       headers={"x-goog-api-key": self.api_key})
            except PermanentProviderError as exc:
                if exc.code != "quota":
                    raise
                log.warning("%s quota used up, not asking again for a while", model)
                self._blocked[model] = time.monotonic() + max(exc.retry_after, 3600)
                error = exc
        raise error
