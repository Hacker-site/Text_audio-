"""One status message per job, edited with throttling."""
from __future__ import annotations

import logging
import time

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError

from keyboards.menus import cancel_keyboard

log = logging.getLogger(__name__)


class Progress:
    def __init__(self, bot: Bot, chat_id: int, message_id: int | None, job_id: str):
        self.bot, self.chat_id, self.message_id, self.job_id = bot, chat_id, message_id, job_id
        self._last = 0.0
        self._last_label = ""

    async def __call__(self, label: str, done: int | None = None, total: int | None = None) -> None:
        now = time.monotonic()
        if label == self._last_label and now - self._last < 3 and done != total:
            return
        self._last, self._last_label = now, label
        text = f"{label}..."
        if total:
            filled = int(10 * (done or 0) / total)
            text += f"\n{'▰' * filled}{'▱' * (10 - filled)} {done}/{total}"
        await self._edit(text, cancel_keyboard(self.job_id))

    async def finish(self, text: str) -> None:
        if not await self._edit(text, None):
            try:
                await self.bot.send_message(self.chat_id, text, parse_mode=None)
            except TelegramAPIError as exc:
                log.warning("could not notify chat: %s", exc)

    async def _edit(self, text: str, markup) -> bool:
        if not self.message_id:
            return False
        try:
            await self.bot.edit_message_text(
                text, chat_id=self.chat_id, message_id=self.message_id,
                reply_markup=markup, parse_mode=None)
            return True
        except TelegramAPIError as exc:
            log.debug("progress edit failed: %s", exc)
            return False
