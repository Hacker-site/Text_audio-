"""TTS provider interface."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Voice:
    id: str
    lang: str
    gender: str   # "female" | "male"
    label: str


@dataclass(frozen=True)
class VoiceOptions:
    voice: Voice
    speed: int = 0
    pitch: int = 0
    style: str = ""   # preset key or free description; only some providers use it


class TTSProvider(ABC):
    name: str
    max_bytes: int | None = None
    max_chars: int = 5000
    supports_pitch = True
    multilingual = False   # True: the same voices speak every language

    @abstractmethod
    def available(self) -> bool: ...

    @abstractmethod
    def voices(self, lang: str) -> list[Voice]: ...

    @abstractmethod
    async def synthesize(self, text: str, options: VoiceOptions, target: Path) -> None:
        """Write encoded audio for `text` to `target`."""

    def pick_voice(self, lang: str, gender: str, voice_id: str = "") -> Voice | None:
        voices = self.voices(lang)
        for voice in voices:
            if voice.id == voice_id:
                return voice
        for voice in voices:
            if voice.gender == gender:
                return voice
        return voices[0] if voices else None
