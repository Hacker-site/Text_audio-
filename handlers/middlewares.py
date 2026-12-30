"""Gatekeeper for every message and button press: registration, rate limit, access."""
from __future__ import annotations

import logging

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message

from admin.access import AccessControl
from handlers.context import App
from keyboards.menus import request_access
from utils.errors import message as error_message
from utils.security import RateLimiter

log = logging.getLogger(__name__)

DENIALS = {
    AccessControl.BANNED: "🚫 You are banned from this bot.\n🚫 आपको इस बॉट से प्रतिबंधित किया गया है।",
    AccessControl.MAINTENANCE: "🛠️ Under maintenance, please try later.\n🛠️ रखरखाव चल रहा है, बाद में कोशिश करें।",
    AccessControl.PRIVATE: "🔒 This bot is private. You need approval.\n🔒 यह बॉट निजी है। अनुमति आवश्यक है।",
}


class AccessMiddleware(BaseMiddleware):
    def __init__(self, app: App):
        self.app = app
        self.limiter = RateLimiter(app.settings.rate_limit_messages, 60)
        self.warned = RateLimiter(1, 60)

    async def __call__(self, handler, event, data):
        user = event.from_user
        chat = event.chat if isinstance(event, Message) else (event.message.chat if event.message else None)
        # Private chats only: files and transcripts should not leak into groups.
        if user is None or user.is_bot or chat is None or chat.type != "private":
            return None
        try:
            await self.app.repo.touch_user(user.id, user.username, user.full_name[:100])
            verdict = await self.app.access.check(user.id)
        except Exception:
            log.exception("database error in access check")
            await self._reply(event, error_message("database"))
            return None

        # Parts of one long pasted text arrive as several messages and must not be dropped.
        long_part = isinstance(event, Message) and len(event.text or "") >= 3500
        if not long_part and not self.app.access.is_admin(user.id) and not self.limiter.allow(user.id):
            if self.warned.allow(user.id):
                await self._reply(event, error_message("rate_limited"))
            return None

        asking = isinstance(event, CallbackQuery) and event.data == "access:request"
        if verdict != AccessControl.ALLOWED and not (verdict == AccessControl.PRIVATE and asking):
            markup = request_access() if verdict == AccessControl.PRIVATE else None
            text = DENIALS[verdict]
            if verdict == AccessControl.PRIVATE:
                text += f"\n\nYour ID: {user.id}"
            await self._reply(event, text, markup)
            return None
        data["app"] = self.app
        return await handler(event, data)

    @staticmethod
    async def _reply(event, text: str, markup=None) -> None:
        if isinstance(event, CallbackQuery):
            await event.answer(text[:200], show_alert=True)
        else:
            await event.answer(text, reply_markup=markup, parse_mode=None)
