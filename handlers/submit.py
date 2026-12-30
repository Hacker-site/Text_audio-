"""Create jobs from user input."""
from __future__ import annotations

import uuid
from dataclasses import asdict

from aiogram.types import Message

from handlers.context import App
from utils.errors import BotError


async def submit_job(app: App, message: Message, user_id: int, kind: str, payload: dict,
                     text: str | None = None) -> None:
    is_admin = app.access.is_admin(user_id)
    job_id = uuid.uuid4().hex[:16]
    status = None
    try:
        if not is_admin and not app.job_limiter.allow(user_id):
            raise BotError("rate_limited")
        status = await message.answer("⏳ Queued / कतार में...")
        payload.update(
            status_message_id=status.message_id,
            prefs=asdict(await app.repo.get_prefs(user_id)),
            provider=await (app.tts_provider() if kind == "tts" else app.stt_provider()))
        if text is not None:   # written before queuing so a worker always finds it
            (app.storage.path(job_id) / "input.txt").write_text(text, encoding="utf-8")
        await app.queue.submit(user_id, message.chat.id, kind, payload, job_id)
    except BotError as exc:
        app.storage.remove(job_id)
        if status:
            await status.edit_text(exc.user_message, parse_mode=None)
        else:
            await message.answer(exc.user_message, parse_mode=None)
