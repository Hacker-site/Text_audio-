"""Google Cloud Text-to-Speech (official REST API, needs GOOGLE_TTS_API_KEY)."""
from __future__ import annotations

import base64
from pathlib import Path

from services import http
from services.tts.base import TTSProvider, Voice, VoiceOptions
from utils.errors import ProviderError

_LOCALES = {
    "hi": "hi-IN", "en": "en-IN", "bn": "bn-IN", "ta": "ta-IN", "te": "te-IN", "mr": "mr-IN",
    "gu": "gu-IN", "kn": "kn-IN", "ml": "ml-IN", "pa": "pa-IN", "ur": "ur-IN", "es": "es-ES",
    "fr": "fr-FR", "de": "de-DE", "pt": "pt-BR", "ru": "ru-RU", "ar": "ar-XA", "ja": "ja-JP",
    "zh": "cmn-CN",
}


class GoogleTTS(TTSProvider):
    name = "google"
    max_bytes = 4800   # API limit is 5000 bytes per request
    max_chars = 4800
    url = "https://texttospeech.googleapis.com/v1/text:synthesize"

    def __init__(self, api_key: str, timeout: float):
        self.api_key, self.timeout = api_key, timeout

    def available(self) -> bool:
        return bool(self.api_key)

    def voices(self, lang: str) -> list[Voice]:
        locale = _LOCALES.get(lang)
        if not locale:
            return []
        # Without a voice name Google picks its default voice for the locale and gender.
        return [Voice(f"{locale}:{g.upper()}", lang, g, f"Google {locale} {g}") for g in ("female", "male")]

    async def synthesize(self, text: str, options: VoiceOptions, target: Path) -> None:
        locale, gender = options.voice.id.split(":")
        body = {
            "input": {"text": text},
            "voice": {"languageCode": locale, "ssmlGender": gender},
            "audioConfig": {
                "audioEncoding": "MP3",
                "speakingRate": max(0.5, min(2.0, 1 + options.speed / 100)),
                "pitch": max(-20, min(20, options.pitch)),
            },
        }
        data = await http.post(self.url, self.timeout, as_json=True, json=body,
                               headers={"X-Goog-Api-Key": self.api_key})
        audio = data.get("audioContent")
        if not audio:
            raise ProviderError("api_failure", "google returned no audio")
        target.write_bytes(base64.b64decode(audio))
