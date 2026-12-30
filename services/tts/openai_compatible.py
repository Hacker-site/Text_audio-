"""Any service exposing the OpenAI `/audio/speech` API."""
from __future__ import annotations

from pathlib import Path

from services import http
from services.tts.base import TTSProvider, Voice, VoiceOptions
from utils.errors import ProviderError

_VOICES = [("nova", "female"), ("onyx", "male"), ("shimmer", "female"), ("echo", "male")]


class OpenAICompatibleTTS(TTSProvider):
    name = "openai"
    max_chars = 4000
    supports_pitch = False

    def __init__(self, api_key: str, base_url: str, model: str, timeout: float):
        self.api_key, self.base_url, self.model, self.timeout = api_key, base_url, model, timeout

    def available(self) -> bool:
        return bool(self.api_key)

    def voices(self, lang: str) -> list[Voice]:
        return [Voice(v, lang, g, v.title()) for v, g in _VOICES]

    async def synthesize(self, text: str, options: VoiceOptions, target: Path) -> None:
        body = {
            "model": self.model, "input": text, "voice": options.voice.id, "response_format": "mp3",
            "speed": max(0.25, min(4.0, 1 + options.speed / 100)),
        }
        audio = await http.post(f"{self.base_url}/audio/speech", self.timeout, as_json=False, json=body,
                                headers={"Authorization": f"Bearer {self.api_key}"})
        if not audio:
            raise ProviderError("api_failure", "no audio returned")
        target.write_bytes(audio)
