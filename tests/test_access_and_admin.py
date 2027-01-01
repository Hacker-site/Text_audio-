from datetime import datetime, timezone

import pytest
from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.types import CallbackQuery, Chat, Message, Update, User
from conftest import ADMIN, FakeSTT, FakeTTS, make_settings

from admin.access import AccessControl
from admin.commands import apply_user_action, parse_user_id
from bot import build_dispatcher
from config import ConfigError, load_settings
from database.db import to_postgres
from handlers.context import App
from handlers.inputs import TextAssembler
from services.storage.tempfiles import JobStorage
from services.stt.manager import STTManager
from services.tts.manager import TTSManager
from utils.errors import MESSAGES, message
from utils.security import RateLimiter, is_audio_upload, safe_filename


class RecordingSession(BaseSession):
    def __init__(self):
        super().__init__()
        self.requests = []

    async def close(self):
        pass

    async def make_request(self, bot, method, timeout=None):
        self.requests.append(method)
        if type(method).__name__ in ("SendMessage", "EditMessageText"):
            return Message(message_id=999, date=datetime.now(timezone.utc),
                           chat=Chat(id=1, type="private"), text="x")
        return True

    async def stream_content(self, *args, **kwargs):
        yield b""

    def texts(self):
        return [getattr(r, "text", "") or "" for r in self.requests]


class Queue:
    def __init__(self):
        self.jobs = []

    async def submit(self, *args):
        self.jobs.append(args)

    async def cancel(self, *args):
        return False


@pytest.fixture
def harness(tmp_path, repo):
    settings = make_settings(tmp_path)
    app = App(settings, repo, AccessControl(repo, settings.admin_ids, "private"),
              JobStorage(settings.jobs_dir), TTSManager(settings, {"fake": FakeTTS()}),
              STTManager(settings, {"fake": FakeSTT()}), Queue(), RateLimiter(100, 3600))
    session = RecordingSession()
    bot = Bot("123456:TEST", session=session)
    dispatcher = build_dispatcher(app)
    counter = iter(range(1, 1000))

    async def send(user_id, text, chat_type="private"):
        number = next(counter)
        update = Update(update_id=number, message=Message(
            message_id=number, date=datetime.now(timezone.utc), chat=Chat(id=user_id, type=chat_type),
            from_user=User(id=user_id, is_bot=False, first_name="U"), text=text,
            entities=[{"type": "bot_command", "offset": 0, "length": len(text.split()[0])}]
            if text.startswith("/") else None))
        session.requests.clear()
        await dispatcher.feed_update(bot, update)
        return "\n".join(session.texts())

    async def press(user_id, data):
        number = next(counter)
        message = Message(message_id=500, date=datetime.now(timezone.utc),
                          chat=Chat(id=user_id, type="private"), text="menu").as_(bot)
        update = Update(update_id=number, callback_query=CallbackQuery(
            id=str(number), chat_instance="1", data=data, message=message,
            from_user=User(id=user_id, is_bot=False, first_name="U")))
        session.requests.clear()
        await dispatcher.feed_update(bot, update)
        return "\n".join(session.texts())

    send.press = press
    send.requests = lambda: session.requests
    return app, send


async def test_private_mode_blocks_until_approved(harness):
    app, send = harness
    assert "private" in await send(5, "hello")
    assert app.queue.jobs == []
    assert "approved" in await send(ADMIN, "/adduser 5")
    await send(5, "hello")
    assert len(app.queue.jobs) == 1


async def test_public_private_commands(harness):
    app, send = harness
    assert "PUBLIC" in await send(ADMIN, "/public")
    await send(6, "hello")
    assert len(app.queue.jobs) == 1
    assert "PRIVATE" in await send(ADMIN, "/private")
    assert "private" in await send(6, "hello again")


async def test_non_admin_cannot_use_admin_commands(harness):
    app, send = harness
    await send(ADMIN, "/public")
    for command in ("/private", "/admin", "/ban 7", "/maintenance", "/broadcast hi", "/users"):
        await send(7, command)
    assert await app.access.mode() == "public"
    assert not await app.access.maintenance()
    assert (await app.repo.get_user(7))["status"] == "pending"


async def test_ban_unban_maintenance_and_stats(harness):
    app, send = harness
    await send(ADMIN, "/public")
    await send(8, "/start")
    await send(ADMIN, "/ban 8")
    assert "banned" in await send(8, "hello")
    await send(ADMIN, "/unban 8")
    await send(ADMIN, "/maintenance on")
    assert "maintenance" in await send(8, "hello")
    assert "Total users: 2" in await send(ADMIN, "/status")
    assert "cannot" in await apply_user_action(app, "ban", ADMIN)
    assert app.queue.jobs == []


async def test_groups_are_ignored(harness):
    app, send = harness
    await send(ADMIN, "/public")
    assert await send(9, "hello", chat_type="group") == ""


async def test_long_paste_is_reassembled():
    import asyncio
    assembler = TextAssembler(delay=0.05)
    first = asyncio.create_task(assembler.add(1, 11, "a" * 4096))
    await asyncio.sleep(0.01)
    second = asyncio.create_task(assembler.add(1, 12, "tail"))
    assert await first is None
    assert await second == "a" * 4096 + "\ntail"
    assert await assembler.add(1, 13, "short") == "short"


async def test_every_button_works_without_errors(harness):
    app, send = harness
    session_send = send
    await session_send(ADMIN, "/start")
    buttons = ["menu:main", "menu:stt", "menu:tts", "menu:lang", "menu:voice", "menu:voices", "menu:files",
               "menu:help", "lyrics:toggle", "menu:style", "style:sad",
               "langmenu:tts", "langmenu:stt", "lang:tts:hi", "lang:stt:en", "menu:voices",
               "voice:m", "voice:", "set:gender:male", "set:speed:10", "set:speed:-10", "set:pitch:2",
               "set:audio_format:wav", "set:srt:toggle", "noop", "file:none", "files:clear", "cancel:none",
               "adm:public:0", "adm:private:0", "adm:maintenance:0", "adm:maintenance:0", "adm:status:0",
               "adm:users:0", "adm:settings:0", "adm:broadcast:0", "prov:tts:fake", "prov:stt:fake",
               "bc:cancel", "access:request"]
    for data in buttons:
        texts = await send.press(ADMIN, data)
        assert "Something went wrong" not in texts, data
        assert send.requests(), data       # every button gets an answer
    prefs = await app.repo.get_prefs(ADMIN)
    assert (prefs.tts_lang, prefs.stt_lang, prefs.gender, prefs.audio_format) == ("hi", "en", "male", "wav")


async def test_request_approve_and_unknown_command(harness):
    app, send = harness
    await send(5, "/start")
    await send.press(5, "access:request")
    assert any("Access request" in (getattr(r, "text", "") or "") for r in send.requests())
    await send.press(5, "adm:approve:5")          # a non-admin cannot approve themselves
    assert (await app.repo.get_user(5))["status"] == "pending"
    await send.press(ADMIN, "adm:approve:5")
    assert (await app.repo.get_user(5))["status"] == "approved"
    assert "Unknown command" in await send(5, "/ban 6")


def test_security_helpers():
    assert safe_filename("../../etc/passwd") == "passwd"
    assert safe_filename("..\\..\\x;rm -rf.mp3") == "x_rm -rf"
    assert safe_filename("मेरी कहानी.txt") == "मेरी कहानी"
    assert safe_filename("...") == "file"
    assert is_audio_upload("a.MP3", None) and not is_audio_upload("a.exe", "audio/mpeg")
    assert parse_user_id("123") == 123 and parse_user_id("-1") is None and parse_user_id("१२") is None
    limiter = RateLimiter(2, 60, clock=lambda: 0)
    assert [limiter.allow(1) for _ in range(3)] == [True, True, False]


def test_config_and_errors(tmp_path):
    with pytest.raises(ConfigError):
        load_settings({})
    with pytest.raises(ConfigError):
        load_settings({"BOT_TOKEN": "1:a"})
    assert make_settings(tmp_path, MAX_DOWNLOAD_MB=500).max_download_mb == 20
    assert "123456:TEST" not in repr(make_settings(tmp_path))
    for code in MESSAGES:
        assert message(code, limit=1).count("❌") == 2
    assert to_postgres("a=? AND b=?") == "a=$1 AND b=$2"
