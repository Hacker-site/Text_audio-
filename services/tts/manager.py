"""Chunk, synthesise, retry, resume and merge."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import shutil
from dataclasses import dataclass
from pathlib import Path

from config import Settings
from database.repo import Preferences
from services.audio import ffmpeg
from services.tts.base import TTSProvider, VoiceOptions
from services.tts.edge import EdgeTTS
from services.tts.gemini import GeminiTTS
from services.tts.google import GoogleTTS
from services.tts.openai_compatible import OpenAICompatibleTTS
from utils.errors import BotError, PermanentProviderError, ProviderError
from utils.retry import retry
from utils.text import chunk_text, detect_language

log = logging.getLogger(__name__)


@dataclass
class SpeechResult:
    files: list[Path]
    provider: str
    voice: str
    chunks: int


def build_tts_providers(s: Settings) -> dict[str, TTSProvider]:
    return {p.name: p for p in (
        EdgeTTS(),
        GeminiTTS(s.gemini_api_key, s.gemini_tts_model, s.request_timeout),
        GoogleTTS(s.google_tts_api_key, s.request_timeout),
        OpenAICompatibleTTS(s.openai_tts_api_key, s.openai_tts_base_url, s.openai_tts_model,
                            s.request_timeout),
    )}


class TTSManager:
    def __init__(self, settings: Settings, providers: dict[str, TTSProvider] | None = None,
                 retry_delay: float = 2.0):
        self.settings = settings
        self.providers = providers if providers is not None else build_tts_providers(settings)
        self.retry_delay = retry_delay

    def chain(self, preferred: str) -> list[TTSProvider]:
        names = [preferred, *self.settings.tts_fallbacks]
        chosen = [self.providers[n] for n in dict.fromkeys(names)
                  if n in self.providers and self.providers[n].available()]
        # A wrong provider name must not disable the bot while another one is configured.
        return chosen or [p for p in self.providers.values() if p.available()]

    async def synthesize(self, text: str, prefs: Preferences, preferred: str, work: Path,
                         progress=None) -> SpeechResult:
        if not text.strip():
            raise BotError("empty_text")
        if len(text) > self.settings.max_tts_chars:
            raise BotError("text_too_long", limit=self.settings.max_tts_chars)
        lang = detect_language(text) if prefs.tts_lang == "auto" else prefs.tts_lang
        error: BotError = PermanentProviderError()
        for provider in self.chain(preferred):
            voice = provider.pick_voice(lang, prefs.gender, prefs.voice)
            if voice is None:
                continue
            try:
                # A fallback provider restarts the whole job so one recording never mixes voices.
                return await self._run(provider, VoiceOptions(voice, prefs.speed, prefs.pitch, prefs.style),
                                       text, prefs.audio_format, work, progress)
            except (ProviderError, PermanentProviderError) as exc:
                log.error("TTS provider %s failed: %s", provider.name, exc)
                error = exc
        raise error

    async def _run(self, provider, options, text, fmt, work: Path, progress) -> SpeechResult:
        chunks = chunk_text(text, min(self.settings.tts_chunk_chars, provider.max_chars), provider.max_bytes)
        if not chunks:
            raise BotError("empty_text")
        # Finished chunks are reused after a restart; the key covers text and voice settings.
        key = hashlib.sha256(json.dumps(
            [provider.name, options.voice.id, options.speed, options.pitch, options.style,
             chunks]).encode()).hexdigest()[:16]
        parts_dir = work / f"tts_{key}"
        parts_dir.mkdir(exist_ok=True)
        segments = [parts_dir / f"{i:06d}.flac" for i in range(len(chunks))]
        semaphore = asyncio.Semaphore(self.settings.tts_concurrency)
        done = 0

        async def one(index: int) -> None:
            nonlocal done
            async with semaphore:
                target = segments[index]
                if not target.exists():
                    raw = parts_dir / f"{index:06d}.raw"
                    await retry(lambda: provider.synthesize(chunks[index], options, raw),
                                self.settings.retries, self.settings.request_timeout, self.retry_delay)
                    temp = parts_dir / f"{index:06d}.tmp.flac"
                    await ffmpeg.to_segment(raw, temp, self.settings.ffmpeg_timeout)
                    temp.replace(target)
                    raw.unlink(missing_ok=True)
                done += 1
                if progress:
                    await progress("🎙️ Generating voice", done, len(chunks))

        tasks = [asyncio.create_task(one(i)) for i in range(len(chunks))]
        try:
            await asyncio.gather(*tasks)
        except BaseException:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise
        if progress:
            await progress("🔄 Merging audio", None, None)
        out_dir = work / "output"
        shutil.rmtree(out_dir, ignore_errors=True)
        out_dir.mkdir()
        files = await ffmpeg.merge(segments, out_dir, fmt, self.settings.max_upload_bytes,
                                   self.settings.ffmpeg_timeout)
        return SpeechResult(files, provider.name, options.voice.label, len(chunks))
