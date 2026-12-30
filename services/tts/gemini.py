"""Google Gemini TTS: expressive speech that follows the emotion of the text.

Uses the Interactions API with GEMINI_API_KEY. The free tier has small quotas and
Google may use free-tier content to improve its products.
"""
from __future__ import annotations

import base64
from pathlib import Path

from services import http
from services.tts.base import TTSProvider, Voice, VoiceOptions
from utils.errors import ProviderError

_VOICES = [("Sulafat", "female"), ("Charon", "male"), ("Kore", "female"), ("Puck", "male"),
           ("Aoede", "female"), ("Achird", "male")]

STYLE = ("Speak like a real person, never like a machine. Understand the meaning of the text and let "
         "the matching emotion come through naturally: joy, sadness, anger, fear, surprise, love or calm. "
         "Change tone and pauses as the story changes. Do not overact.")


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
    url = "https://generativelanguage.googleapis.com/v1beta/interactions"

    def __init__(self, api_key: str, model: str, timeout: float):
        self.api_key, self.model, self.timeout = api_key, model, timeout

    def available(self) -> bool:
        return bool(self.api_key)

    def voices(self, lang: str) -> list[Voice]:
        return [Voice(v, lang, g, v) for v, g in _VOICES]   # every voice is multilingual

    async def synthesize(self, text: str, options: VoiceOptions, target: Path) -> None:
        body = {
            "model": self.model,
            "input": [{"type": "user_input", "content": [{
                "type": "text", "text": text,
                "annotations": [{"type": "speech_metadata", "style": STYLE + _pace(options.speed)}]}]}],
            "response_format": {"type": "audio"},
            "generation_config": {"speech_config": [{"voice": options.voice.id}]},
        }
        data = await http.post(self.url, self.timeout, as_json=True, json=body,
                               headers={"x-goog-api-key": self.api_key})
        audio = _extract_audio(data)
        if not audio:
            raise ProviderError("api_failure", "gemini returned no audio")
        target.write_bytes(base64.b64decode(audio))
