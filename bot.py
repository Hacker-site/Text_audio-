"""WEBCYBER AI VOICE BOT — entry point."""
from __future__ import annotations

import asyncio
import contextlib
import logging
import shutil
import sys
from pathlib import Path

from aiogram import Bot, Dispatcher, Router
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.telegram import TelegramAPIServer
from aiogram.types import BotCommand, BotCommandScopeChat, ErrorEvent
from aiohttp import web

from admin.access import AccessControl
from admin.commands import build_admin_router
from config import ConfigError, Settings, load_settings
from database.db import Database
from database.repo import Repo
from handlers import inputs, menu
from handlers.context import App
from handlers.middlewares import AccessMiddleware
from services.storage.github_backup import BackupError, GitHubBackup
from services.storage.large_files import LargeFileDownloader
from services.storage.tempfiles import JobStorage
from services.stt.manager import STTManager
from services.tts.manager import TTSManager
from utils.errors import message as error_message
from utils.keepalive import keep_awake
from utils.logging import setup_logging
from utils.security import RateLimiter
from workers.processors import Processor
from workers.queue import JobQueue

log = logging.getLogger("bot")

USER_COMMANDS = [("start", "Main menu"), ("help", "Help / सहायता"), ("id", "My Telegram ID")]
ADMIN_COMMANDS = [("admin", "Admin panel"), ("status", "Bot status"), ("users", "Users"),
                  ("public", "Public mode"), ("private", "Private mode"), ("maintenance", "Maintenance on/off"),
                  ("broadcast", "Message all users"), ("settings", "Providers and limits"),
                  ("adduser", "Approve a user"), ("removeuser", "Remove a user"),
                  ("ban", "Ban a user"), ("unban", "Unban a user")]


def build_bot(settings: Settings) -> Bot:
    session = None
    if settings.telegram_api_url:
        server = TelegramAPIServer.from_base(settings.telegram_api_url, is_local=settings.telegram_api_local)
        session = AiohttpSession(api=server)
    return Bot(settings.bot_token, session=session)


def build_dispatcher(app: App) -> Dispatcher:
    dispatcher = Dispatcher()
    gate = AccessMiddleware(app)
    dispatcher.message.middleware(gate)
    dispatcher.callback_query.middleware(gate)

    errors = Router(name="errors")

    @errors.errors()
    async def on_error(event: ErrorEvent):
        if "query is too old" in str(event.exception):   # button pressed while the bot was asleep
            return True
        log.error("unhandled update error", exc_info=event.exception)
        source = event.update.message or (event.update.callback_query and event.update.callback_query.message)
        if source:
            with contextlib.suppress(Exception):
                await source.answer(error_message("unknown"))
        return True

    # Routers can be attached only once, so build fresh ones for each dispatcher.
    for router in (errors, build_admin_router(app.settings.admin_ids), menu.router, inputs.router):
        router._parent_router = None
        dispatcher.include_router(router)
    return dispatcher


async def cleanup_loop(app: App) -> None:
    ttl = app.settings.temp_ttl_hours * 3600
    while True:
        try:
            app.storage.cleanup(set(await app.repo.unfinished_jobs()), ttl)
            await app.repo.purge_old_jobs(30 * 86400)
        except Exception:
            log.exception("cleanup failed")
        await asyncio.sleep(3600)


async def start_health_server(port: int) -> web.AppRunner:
    async def health(_):
        return web.json_response({"status": "ok"})

    application = web.Application()
    application.router.add_get("/", health)
    application.router.add_get("/health", health)
    runner = web.AppRunner(application, access_log=None)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", port).start()
    return runner


async def run(settings: Settings) -> None:
    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            raise ConfigError(f"{tool} is not installed. Install FFmpeg first.")
    backup = None
    if settings.github_backup_repo:
        backup = GitHubBackup(settings.github_backup_repo, settings.github_backup_token,
                              Path(settings.database_url.removeprefix("sqlite:///")))
        try:
            if await backup.restore():
                log.info("database restored from GitHub")
        except BackupError as exc:
            raise ConfigError(f"GitHub backup: {exc}") from exc
    db = Database(settings.database_url)
    await db.connect()
    repo = Repo(db)
    storage = JobStorage(settings.jobs_dir)
    bot = build_bot(settings)
    tts, stt = TTSManager(settings), STTManager(settings)
    for kind, chain in (("Text-to-voice", tts.chain(settings.tts_provider)),
                        ("Audio-to-text", stt.chain(settings.stt_provider))):
        if chain:
            log.info("%s providers: %s", kind, ", ".join(p.name for p in chain))
        else:
            log.error("%s has NO usable provider. Check the API key variables.", kind)
    large = None
    if settings.telegram_api_id and settings.telegram_api_hash and not settings.telegram_api_url:
        large = LargeFileDownloader(settings.telegram_api_id, settings.telegram_api_hash, settings.bot_token)
    log.info("Largest download: %d MB", settings.max_download_mb)
    processor = Processor(bot, settings, repo, storage, tts, stt, large)
    queue = JobQueue(repo, storage, processor, processor.notify_error, settings.workers,
                     settings.max_queue_size, settings.max_active_jobs_per_user, settings.job_timeout)
    app = App(settings, repo, AccessControl(repo, settings.admin_ids, settings.default_mode), storage,
              tts, stt, queue, RateLimiter(settings.rate_limit_jobs_per_hour, 3600))
    dispatcher = build_dispatcher(app)

    health = await start_health_server(settings.health_port) if settings.health_port else None
    cleaner = saver = pinger = None
    try:
        me = await bot.get_me()
        if settings.bot_username and settings.bot_username.lower() != (me.username or "").lower():
            log.warning("BOT_USERNAME is @%s but the token belongs to @%s", settings.bot_username, me.username)
        await bot.set_my_commands([BotCommand(command=c, description=d) for c, d in USER_COMMANDS])
        for admin_id in settings.admin_ids:
            with contextlib.suppress(Exception):   # fails until the admin has pressed Start
                await bot.set_my_commands(
                    [BotCommand(command=c, description=d) for c, d in USER_COMMANDS + ADMIN_COMMANDS],
                    scope=BotCommandScopeChat(chat_id=admin_id))
        await queue.start()
        cleaner = asyncio.create_task(cleanup_loop(app))
        if backup:
            saver = asyncio.create_task(backup.run(settings.github_backup_interval))
        if health and settings.keepalive_url:
            pinger = asyncio.create_task(keep_awake(settings.keepalive_url))
        log.info("@%s started (mode: %s)", me.username, await app.access.mode())
        await dispatcher.start_polling(bot, allowed_updates=["message", "callback_query"])
    finally:
        if cleaner:
            cleaner.cancel()
        if pinger:
            pinger.cancel()
        await queue.stop()
        if saver:
            saver.cancel()
            await asyncio.gather(saver, return_exceptions=True)
        if backup:
            try:
                await backup.upload()
            except Exception:
                log.exception("final database backup failed")
        if large:
            await large.close()
        if health:
            await health.cleanup()
        await bot.session.close()
        await db.close()


def main() -> None:
    try:
        settings = load_settings()
        setup_logging(settings.log_level, (settings.bot_token, settings.google_tts_api_key,
                                           settings.openai_tts_api_key, settings.stt_api_key,
                                           settings.gemini_api_key,
                                           settings.telegram_api_hash,
                                           settings.database_url, settings.github_backup_token))
        asyncio.run(run(settings))
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
