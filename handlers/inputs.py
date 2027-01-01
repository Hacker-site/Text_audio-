"""Incoming text, TXT documents, voice notes and audio files."""
from __future__ import annotations

import asyncio

from aiogram import F, Router
from aiogram.types import Message

from handlers.context import App
from handlers.submit import submit_job
from utils.errors import BotError, message as error_message
from utils.security import extension_of, is_audio_upload, safe_filename
from utils.text import clean_text

router = Router(name="inputs")

# Telegram clients split a long paste into several messages of up to 4096 characters.
SPLIT_THRESHOLD = 3500


class TextAssembler:
    """Joins the pieces of one long paste, ordered by message id."""

    def __init__(self, delay: float = 2.0):
        self.delay = delay
        self._parts: dict[int, dict[int, str]] = {}
        self._version: dict[int, int] = {}

    async def add(self, user_id: int, message_id: int, text: str) -> str | None:
        """Return the full text to the last caller, None to all earlier ones."""
        if len(text) < SPLIT_THRESHOLD and user_id not in self._parts:
            return text
        self._parts.setdefault(user_id, {})[message_id] = text
        version = self._version[user_id] = self._version.get(user_id, 0) + 1
        await asyncio.sleep(self.delay)
        if self._version.get(user_id) != version:
            return None
        parts = self._parts.pop(user_id)
        self._version.pop(user_id)
        return "\n".join(parts[k] for k in sorted(parts))


assembler = TextAssembler()


def _too_large(app: App, size: int | None) -> str | None:
    if size and size > app.settings.max_download_bytes:
        hint = ""
        if not app.settings.telegram_api_local and app.settings.max_download_mb <= 20:
            hint = ("\nTelegram limits bot downloads to 20 MB. Split or compress the file."
                    "\nबॉट 20 MB तक ही डाउनलोड कर सकता है। फ़ाइल को छोटा करें।"
                    "\nAdmin: set TELEGRAM_API_ID and TELEGRAM_API_HASH to allow larger files.")
        return error_message("file_too_large", limit=app.settings.max_download_mb) + hint
    return None


@router.message(F.voice | F.audio | F.video_note)
async def on_audio(message: Message, app: App):
    media = message.voice or message.audio or message.video_note
    name = getattr(media, "file_name", None)
    if message.audio and not is_audio_upload(name, media.mime_type):
        return await message.answer(error_message("unsupported_format"))
    await _submit_audio(message, app, media, name,
                        extension_of(name) or (".mp4" if message.video_note else ".ogg"))


@router.message(F.document)
async def on_document(message: Message, app: App):
    doc = message.document
    ext = extension_of(doc.file_name)
    if ext == ".txt" or (not ext and doc.mime_type == "text/plain"):
        # A character is at most 4 bytes, so bigger files cannot be within the limit.
        if (doc.file_size or 0) > app.settings.max_tts_chars * 4:
            return await message.answer(error_message("text_too_long", limit=app.settings.max_tts_chars))
        if error := _too_large(app, doc.file_size):
            return await message.answer(error)
        return await submit_job(app, message, message.from_user.id, "tts",
                                {"file_id": doc.file_id, "message_id": message.message_id,
                                 "size": doc.file_size or 0, "name": safe_filename(doc.file_name, "speech")})
    if is_audio_upload(doc.file_name, doc.mime_type):
        return await _submit_audio(message, app, doc, doc.file_name, ext or ".bin")
    await message.answer(error_message("unsupported_format"))


async def _submit_audio(message: Message, app: App, media, name: str | None, ext: str) -> None:
    if error := _too_large(app, media.file_size):
        await message.answer(error)
        return
    duration = getattr(media, "duration", None)
    if duration and duration > app.settings.max_audio_minutes * 60:
        await message.answer(BotError("audio_too_long", limit=app.settings.max_audio_minutes).user_message)
        return
    await submit_job(app, message, message.from_user.id, "stt",
                     {"file_id": media.file_id, "message_id": message.message_id,
                      "size": media.file_size or 0, "ext": ext, "name": safe_filename(name, "transcript")})


@router.message(F.text & ~F.text.startswith("/"))
async def on_text(message: Message, app: App):
    text = await assembler.add(message.from_user.id, message.message_id, message.text)
    if text is None:
        return
    if not clean_text(text):
        return await message.answer(error_message("empty_text"))
    if len(text) > app.settings.max_tts_chars:
        return await message.answer(error_message("text_too_long", limit=app.settings.max_tts_chars))
    await submit_job(app, message, message.from_user.id, "tts", {"name": "speech"}, text=text)


@router.message(F.text.startswith("/"))
async def on_unknown_command(message: Message):
    await message.answer("Unknown command. Use /help\nअज्ञात कमांड। /help देखें।")


@router.message()
async def on_other(message: Message):
    await message.answer(error_message("unsupported_format"))
