"""Normalise, split at pauses, transcribe with retry/resume and merge."""
from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass
from pathlib import Path

from config import Settings
from services.audio import ffmpeg
from services.audio.chunking import plan_chunks
from services.stt.base import STTProvider
from services.stt.faster_whisper import FasterWhisperSTT
from services.stt.gemini import GeminiSTT
from services.stt.openai_compatible import OpenAICompatibleSTT
from services.stt.transcript import ChunkResult, Segment, merge_chunks, to_lyrics, to_paragraphs, to_srt
from utils.errors import BotError, PermanentProviderError, ProviderError
from utils.retry import retry

log = logging.getLogger(__name__)

# Long pieces make Whisper skip sung lines, so songs are sent in short overlapping ones.
SONG_CHUNK_SECONDS = 40
SONG_OVERLAP_SECONDS = 4.0
_LANGUAGE_CODES = {
    "hindi": "hi", "english": "en", "bengali": "bn", "tamil": "ta", "telugu": "te", "marathi": "mr",
    "gujarati": "gu", "kannada": "kn", "malayalam": "ml", "punjabi": "pa", "urdu": "ur", "spanish": "es",
    "french": "fr", "german": "de", "portuguese": "pt", "russian": "ru", "arabic": "ar",
    "japanese": "ja", "chinese": "zh",
}


def song_language(detected: str) -> str | None:
    """Language code to keep for the rest of a song. Hindustani songs detected as
    Urdu are written in Devanagari; pick Urdu in the menu to get Urdu script."""
    code = _LANGUAGE_CODES.get(detected.lower(), detected.lower())
    if code == "ur":
        return "hi"
    return code if code in _LANGUAGE_CODES.values() else None


@dataclass
class TranscriptResult:
    text: str
    srt: str | None
    language: str
    duration: float
    provider: str
    lyrics: str = ""


def build_stt_providers(s: Settings) -> dict[str, STTProvider]:
    return {p.name: p for p in (
        FasterWhisperSTT(s.whisper_model, s.whisper_device, s.whisper_compute_type),
        OpenAICompatibleSTT(s.stt_api_key, s.stt_api_base_url, s.stt_api_model, s.request_timeout),
        GeminiSTT(s.gemini_api_key, s.gemini_stt_model, s.request_timeout),
    )}


class STTManager:
    def __init__(self, settings: Settings, providers: dict[str, STTProvider] | None = None,
                 retry_delay: float = 2.0):
        self.settings = settings
        self.providers = providers if providers is not None else build_stt_providers(settings)
        self.retry_delay = retry_delay

    def chain(self, preferred: str) -> list[STTProvider]:
        names = [preferred, *self.settings.stt_fallbacks]
        chosen = [self.providers[n] for n in dict.fromkeys(names)
                  if n in self.providers and self.providers[n].available()]
        # A wrong provider name must not disable the bot while another one is configured.
        return chosen or [p for p in self.providers.values() if p.available()]

    async def transcribe(self, source: Path, language: str, preferred: str, work: Path,
                         progress=None, song: bool = False) -> TranscriptResult:
        providers = self.chain(preferred)
        gemini = self.providers.get("gemini")
        if song and gemini and gemini.available():   # best for singing; the others stay as backup
            providers = [gemini, *[p for p in providers if p is not gemini]]
        if not providers:
            raise PermanentProviderError()
        s = self.settings
        if progress:
            await progress("🔄 Processing audio", None, None)
        full = work / "full.flac"
        duration = await ffmpeg.normalize_for_stt(source, full, s.ffmpeg_timeout,
                                                  ffmpeg.SONG_FILTER if song else "")
        if duration > s.max_audio_minutes * 60:
            raise BotError("audio_too_long", limit=s.max_audio_minutes)
        size = min(SONG_CHUNK_SECONDS, s.stt_chunk_seconds) if song else s.stt_chunk_seconds
        silences = await ffmpeg.detect_silences(full, s.ffmpeg_timeout) if duration > min(size, 60) else []

        error: BotError = PermanentProviderError()
        for provider in providers:
            try:
                return await self._run(provider, full, duration, silences, language, work, progress,
                                       size, song)
            except (ProviderError, PermanentProviderError) as exc:
                log.error("STT provider %s failed: %s", provider.name, exc)
                error = exc
        raise error

    async def _run(self, provider, full, duration, silences, language, work, progress,
                   size, song) -> TranscriptResult:
        s = self.settings
        # A provider with its own size (Gemini) gets about one song per request, saving quota.
        size = getattr(provider, "chunk_seconds", size)
        overlap = (SONG_OVERLAP_SECONDS if song else 2.0) if provider.has_timestamps else 0.0
        chunks = plan_chunks(duration, silences, size, overlap)
        cache = work / f"stt_{provider.name}_{language}_{size}_{int(song)}"
        cache.mkdir(exist_ok=True)
        results: list[ChunkResult] = []
        forced = None if language == "auto" else language
        for chunk in chunks:
            if progress:
                await progress("🧠 Converting speech to text", chunk.index, len(chunks))
            saved = cache / f"{chunk.index:05d}.json"
            if saved.exists():
                data = json.loads(saved.read_text(encoding="utf-8"))
                result = ChunkResult([Segment(**x) for x in data["segments"]],
                                     data["language"], data["timestamps"])
            else:
                piece = cache / f"{chunk.index:05d}.flac"
                await ffmpeg.extract_segment(full, piece, chunk.start, chunk.end, s.ffmpeg_timeout)
                # Local transcription of a long chunk on a CPU can be slow, so allow the job timeout.
                timeout = s.job_timeout if provider.name == "faster_whisper" else s.request_timeout
                result = await retry(lambda: provider.transcribe(piece, forced, chunk.end - chunk.start),
                                     s.retries, timeout, self.retry_delay)
                temp = saved.with_suffix(".tmp")
                temp.write_text(json.dumps(asdict(result), ensure_ascii=False), encoding="utf-8")
                temp.replace(saved)
                piece.unlink(missing_ok=True)
            results.append(result)
            if song and forced is None and result.segments:
                forced = song_language(result.language)   # same script for the whole song

        segments = merge_chunks(chunks, results)
        if not segments:
            raise BotError("no_speech")
        languages = [r.language for r in results if r.language and r.segments]
        detected = max(set(languages), key=languages.count) if languages else language
        timed = all(r.timestamps for r in results)
        return TranscriptResult(to_paragraphs(segments), to_srt(segments) if timed else None,
                                detected, duration, provider.name, to_lyrics(segments))
