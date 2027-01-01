"""What a TTS or STT job does from download to delivery."""
from __future__ import annotations

import logging

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramNetworkError
from aiogram.types import FSInputFile

from config import Settings
from database.repo import Preferences, Repo
from services.storage.large_files import LargeFileDownloader
from services.storage.tempfiles import JobStorage
from services.stt.manager import STTManager
from services.tts.manager import TTSManager
from utils.errors import BotError
from utils.retry_telegram import with_retry
from utils.text import decode_text
from workers.progress import Progress

log = logging.getLogger(__name__)
PREVIEW_LIMIT = 3500
CLOUD_DOWNLOAD_LIMIT = 20 * 1024 * 1024


class Processor:
    def __init__(self, bot: Bot, settings: Settings, repo: Repo, storage: JobStorage,
                 tts: TTSManager, stt: STTManager, large: LargeFileDownloader | None = None):
        self.bot, self.settings, self.repo, self.storage = bot, settings, repo, storage
        self.tts, self.stt, self.large = tts, stt, large

    def _progress(self, job: dict) -> Progress:
        return Progress(self.bot, job["chat_id"], job["payload"].get("status_message_id"), job["id"])

    async def notify_error(self, job: dict, message: str) -> None:
        await self._progress(job).finish(message)

    async def __call__(self, job: dict) -> None:
        progress = self._progress(job)
        if job["kind"] == "tts":
            await self._tts(job, progress)
        elif job["kind"] == "stt":
            await self._stt(job, progress)
        else:
            raise BotError("unknown", f"unknown job kind {job['kind']}")

    async def _download(self, job: dict, target) -> None:
        payload = job["payload"]
        temp = target.with_suffix(target.suffix + ".part")
        if self.large and payload.get("size", 0) > CLOUD_DOWNLOAD_LIMIT:
            await self.large.download(job["chat_id"], payload["message_id"], temp,
                                      self.settings.max_download_bytes)
            temp.replace(target)
            return
        file_id = payload["file_id"]
        try:
            await with_retry(lambda: self.bot.download(file_id, destination=temp,
                                                       timeout=self.settings.request_timeout),
                             self.settings.retries)
        except TelegramNetworkError as exc:
            raise BotError("network_timeout", str(exc)) from exc
        except (TelegramAPIError, OSError) as exc:
            raise BotError("download", str(exc)) from exc
        if temp.stat().st_size > self.settings.max_download_bytes:
            raise BotError("file_too_large", limit=self.settings.max_download_mb)
        temp.replace(target)

    async def _send(self, job: dict, path, name: str, kind: str = "document") -> None:
        async def send():
            upload = FSInputFile(path, filename=name)
            if kind == "audio":
                return await self.bot.send_audio(job["chat_id"], upload, title=name.rsplit(".", 1)[0],
                                                 request_timeout=self.settings.request_timeout)
            if kind == "voice":
                return await self.bot.send_voice(job["chat_id"], upload,
                                                 request_timeout=self.settings.request_timeout)
            return await self.bot.send_document(job["chat_id"], upload,
                                                request_timeout=self.settings.request_timeout)

        message = await with_retry(send, self.settings.retries)
        media = message.audio or message.voice or message.document
        if media:
            await self.repo.add_file(job["user_id"], name, media.file_id)

    async def _tts(self, job: dict, progress: Progress) -> None:
        payload, work = job["payload"], self.storage.path(job["id"])
        source = work / "input.txt"
        if not source.exists():
            if not payload.get("file_id"):
                raise BotError("interrupted", "input text was lost")
            await progress("⏳ Downloading file")
            await self._download(job, source)
        data = source.read_bytes()
        text = decode_text(data)
        prefs = Preferences(**payload["prefs"])
        result = await self.tts.synthesize(text, prefs, payload["provider"], work, progress)

        await progress("📤 Uploading audio")
        total = len(result.files)
        kind = {"mp3": "audio", "ogg": "voice", "wav": "document"}[prefs.audio_format]
        sent = payload.get("sent", 0)   # never resend parts after a restart
        for number, path in enumerate(result.files, 1):
            if number <= sent:
                continue
            suffix = f"_part{number}of{total}" if total > 1 else ""
            await self._send(job, path, f"{payload['name']}{suffix}.{prefs.audio_format}", kind)
            payload["sent"] = number
            await self.repo.update_payload(job["id"], payload)
        note = ""
        if result.provider != payload["provider"]:
            note = (f"\n⚠️ {payload['provider']} limit/error: backup voice used."
                    f"\n{payload['provider']} की सीमा खत्म या त्रुटि, इसलिए दूसरी आवाज़ इस्तेमाल हुई।")
        await progress.finish(
            f"✅ Processing completed!\nVoice: {result.voice} ({result.provider})\n"
            f"Characters: {len(text):,} · Chunks: {result.chunks} · Files: {total}{note}")

    async def _stt(self, job: dict, progress: Progress) -> None:
        payload, work = job["payload"], self.storage.path(job["id"])
        source = work / f"input{payload['ext']}"
        if not source.exists():
            await progress("⏳ Downloading file")
            await self._download(job, source)
        prefs = Preferences(**payload["prefs"])
        result = await self.stt.transcribe(source, prefs.stt_lang, payload["provider"], work, progress,
                                           song=prefs.lyrics)

        name = payload["name"]
        text = result.lyrics if prefs.lyrics else result.text
        if not text:
            raise BotError("no_speech")
        want_srt = prefs.srt and not prefs.lyrics
        outputs = [(f"{name}.txt", text)]
        if want_srt and result.srt:
            outputs.append((f"{name}.srt", result.srt))
        if len(text) <= PREVIEW_LIMIT:
            await with_retry(lambda: self.bot.send_message(job["chat_id"], text, parse_mode=None),
                             self.settings.retries)
        for filename, content in outputs:
            path = work / f"result{filename[len(name):]}"
            path.write_text(content, encoding="utf-8")
            if path.stat().st_size > self.settings.max_upload_bytes:
                raise BotError("file_too_large", limit=self.settings.max_upload_mb)
            await self._send(job, path, filename)
        note = "" if result.srt or not want_srt else "\nSRT unavailable: this model returns no timestamps."
        if prefs.lyrics and result.provider != "gemini":
            note += ("\n⚠️ Gemini not used (no key, limit or error): song accuracy is lower."
                     "\nGemini इस्तेमाल नहीं हुआ, इसलिए गाने में गलती ज़्यादा हो सकती है।")
        minutes, seconds = divmod(int(result.duration), 60)
        await progress.finish(
            f"✅ Processing completed!\nLength: {minutes}m {seconds}s · Language: {result.language} · "
            f"Engine: {result.provider}{note}")
