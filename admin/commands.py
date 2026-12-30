"""Admin panel. Every handler here is restricted to ADMIN_IDS by a router filter.

Authentication relies on the numeric user ID that Telegram attaches to each update.
"""
from __future__ import annotations

import asyncio
import logging
from html import escape

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError, TelegramRetryAfter
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, Message

from handlers.context import App
from keyboards import menus

log = logging.getLogger(__name__)
PAGE = 10


def parse_user_id(value: str | None) -> int | None:
    value = (value or "").strip()
    if value.isascii() and value.isdigit() and 0 < len(value) <= 15:
        return int(value)
    return None


async def status_text(app: App) -> str:
    stats = await app.repo.stats()
    tts, stt = await app.tts_provider(), await app.stt_provider()
    ready = lambda chain: ", ".join(p.name for p in chain) or "NONE AVAILABLE"  # noqa: E731
    return (
        "📊 <b>Status</b>\n"
        f"Mode: {await app.access.mode()}\nMaintenance: {'on' if await app.access.maintenance() else 'off'}\n"
        f"Active jobs: {await app.repo.active_job_count()}\n\n"
        f"Total users: {stats['total']}\nApproved: {stats['approved']} · Pending: {stats['pending']} · "
        f"Banned: {stats['banned']}\nActive 24h: {stats['active_day']} · 7d: {stats['active_week']}\n"
        f"Jobs submitted: {stats['jobs']}\n\n"
        f"TTS: {escape(tts)} (usable: {escape(ready(app.tts.chain(tts)))})\n"
        f"STT: {escape(stt)} (usable: {escape(ready(app.stt.chain(stt)))})")


async def users_text(app: App, page: int) -> tuple[str, bool]:
    rows = await app.repo.list_users(PAGE + 1, page * PAGE)
    lines = [f"👥 <b>Users</b> (page {page + 1})"]
    for u in rows[:PAGE]:
        who = f"@{u['username']}" if u["username"] else (u["name"] or "-")
        status = "admin" if app.access.is_admin(u["id"]) else u["status"]
        lines.append(f"<code>{u['id']}</code> {escape(who)} — {status}")
    lines.append("\n/adduser ID · /removeuser ID · /ban ID · /unban ID")
    return "\n".join(lines), len(rows) > PAGE


async def settings_view(app: App):
    s = app.settings
    tts, stt = await app.tts_provider(), await app.stt_provider()
    text = (
        "⚙️ <b>Settings</b>\nTap to switch the provider for new jobs. Only configured ones are listed.\n\n"
        f"Download/upload: {s.max_download_mb}/{s.max_upload_mb} MB\n"
        f"Text limit: {s.max_tts_chars:,} · Audio limit: {s.max_audio_minutes} min\n"
        f"Workers: {s.workers} · Jobs per user: {s.max_active_jobs_per_user} · "
        f"Jobs/hour: {s.rate_limit_jobs_per_hour}\nChange limits with environment variables.")
    markup = menus.provider_menu(
        tts, stt, [n for n, p in app.tts.providers.items() if p.available()],
        [n for n, p in app.stt.providers.items() if p.available()])
    return text, markup


USER_ACTIONS = {
    "adduser": ("approved", "✅ User {id} approved"),
    "removeuser": ("pending", "➖ Access removed for {id}"),
    "ban": ("banned", "🚫 User {id} banned"),
    "unban": ("pending", "♻️ User {id} unbanned (in private mode use /adduser to approve)"),
}


async def apply_user_action(app: App, action: str, target: int) -> str:
    status, done = USER_ACTIONS[action]
    if action == "unban":
        user = await app.repo.get_user(target)
        if not user or user["status"] != "banned":
            return f"User {target} is not banned"
    if not await app.access.change_user(target, status):
        return "Admins cannot be changed here. Edit ADMIN_IDS instead."
    return done.format(id=target)


async def broadcast(bot: Bot, app: App, source: tuple[int, int], admin_id: int, delay: float = 0.05) -> None:
    sent = failed = 0
    for user_id in await app.repo.broadcast_targets():
        for _ in range(3):
            try:
                await bot.copy_message(user_id, source[0], source[1])
                sent += 1
                break
            except TelegramRetryAfter as exc:
                await asyncio.sleep(exc.retry_after + 1)
            except TelegramAPIError:
                failed += 1
                break
        else:
            failed += 1
        await asyncio.sleep(delay)
    await bot.send_message(admin_id, f"📣 Broadcast finished. Sent: {sent}, failed: {failed}")


def build_admin_router(admin_ids: frozenset[int]) -> Router:
    router = Router(name="admin")
    router.message.filter(F.from_user.id.in_(admin_ids))
    router.callback_query.filter(F.from_user.id.in_(admin_ids))
    background: set[asyncio.Task] = set()

    async def panel_markup(app: App):
        return menus.admin_menu(await app.access.mode(), await app.access.maintenance())

    @router.message(Command("admin"))
    async def admin_panel(message: Message, app: App):
        await message.answer("🛡️ <b>Admin Control Panel</b>", reply_markup=await panel_markup(app),
                             parse_mode="HTML")

    @router.message(Command("public", "private"))
    async def set_mode(message: Message, command: CommandObject, app: App):
        await app.access.set_mode(command.command.lower())
        await message.answer("🌍 Bot is now PUBLIC." if command.command.lower() == "public"
                             else "🔒 Bot is now PRIVATE (approved users only).")

    @router.message(Command("maintenance"))
    async def maintenance(message: Message, command: CommandObject, app: App):
        arg = (command.args or "").strip().lower()
        enabled = {"on": True, "off": False}.get(arg, not await app.access.maintenance())
        await app.access.set_maintenance(enabled)
        await message.answer(f"🛠️ Maintenance {'ON' if enabled else 'OFF'}")

    @router.message(Command("status"))
    async def status(message: Message, app: App):
        await message.answer(await status_text(app), parse_mode="HTML")

    @router.message(Command("users"))
    async def users(message: Message, app: App):
        text, has_next = await users_text(app, 0)
        await message.answer(text, reply_markup=menus.users_menu(0, has_next), parse_mode="HTML")

    @router.message(Command("settings"))
    async def settings(message: Message, app: App):
        text, markup = await settings_view(app)
        await message.answer(text, reply_markup=markup, parse_mode="HTML")

    @router.message(Command(*USER_ACTIONS))
    async def user_action(message: Message, command: CommandObject, app: App):
        target = parse_user_id(command.args)
        if target is None:
            return await message.answer(f"Usage: /{command.command} 123456789")
        await message.answer(await apply_user_action(app, command.command.lower(), target))

    @router.message(Command("broadcast"))
    async def prepare_broadcast(message: Message, command: CommandObject, app: App):
        if message.reply_to_message:
            source = message.reply_to_message
        elif command.args:
            source = await message.answer(command.args, parse_mode=None)
        else:
            return await message.answer("Usage: /broadcast your message — or reply to a message with /broadcast")
        app.broadcasts[message.from_user.id] = (message.chat.id, source.message_id)
        count = len(await app.repo.broadcast_targets())
        await message.answer(f"Send that message to {count} users?", reply_markup=menus.broadcast_confirm())

    @router.callback_query(F.data.startswith("bc:"))
    async def confirm_broadcast(query: CallbackQuery, app: App, bot: Bot):
        source = app.broadcasts.pop(query.from_user.id, None)
        if query.data == "bc:send" and source:
            task = asyncio.create_task(broadcast(bot, app, source, query.from_user.id))
            background.add(task)
            task.add_done_callback(background.discard)
            await query.message.edit_text("📣 Broadcasting...")
        else:
            await query.message.edit_text("Broadcast cancelled.")
        await query.answer()

    @router.callback_query(F.data.startswith("prov:"))
    async def set_provider(query: CallbackQuery, app: App):
        _, kind, name = query.data.split(":")
        providers = app.tts.providers if kind == "tts" else app.stt.providers
        if kind in ("tts", "stt") and name in providers and providers[name].available():
            await app.repo.set_setting(f"{kind}_provider", name)
            text, markup = await settings_view(app)
            try:
                await query.message.edit_text(text, reply_markup=markup, parse_mode="HTML")
            except TelegramAPIError:
                pass
        await query.answer("Saved ✅")

    @router.callback_query(F.data.startswith("adm:"))
    async def panel(query: CallbackQuery, app: App, bot: Bot):
        _, action, arg = query.data.split(":")
        note = None
        text, markup = "🛡️ <b>Admin Control Panel</b>", None
        if action in ("public", "private"):
            await app.access.set_mode(action)
        elif action == "maintenance":
            await app.access.set_maintenance(not await app.access.maintenance())
        elif action == "status":
            text = await status_text(app)
        elif action == "users":
            page = int(arg)
            text, has_next = await users_text(app, page)
            markup = menus.users_menu(page, has_next)
        elif action == "settings":
            text, markup = await settings_view(app)
        elif action == "broadcast":
            text = "Use <code>/broadcast your message</code>, or reply to any message with /broadcast."
        elif action in ("approve", "ban"):
            target = int(arg)
            note = await apply_user_action(app, "adduser" if action == "approve" else "ban", target)
            await query.message.edit_text(f"{query.message.text}\n\n{note}", parse_mode=None)
            if action == "approve":
                try:
                    await bot.send_message(target, "✅ Access approved. Send /start\n✅ अनुमति मिल गई।")
                except TelegramAPIError as exc:
                    log.info("could not notify approved user: %s", exc)
            return await query.answer(note)
        try:
            await query.message.edit_text(text, reply_markup=markup or await panel_markup(app),
                                          parse_mode="HTML")
        except TelegramAPIError as exc:
            log.debug("panel not updated: %s", exc)
        await query.answer(note)

    return router
