"""Run the real bot.run() against a local stand-in for the Telegram, TTS and STT HTTP APIs."""
import asyncio
import time
from functools import partial

from aiogram.methods import GetMe
from aiohttp import web
from conftest import ADMIN, make_settings, tone

from bot import run
from services.storage.github_backup import GitHubBackup


async def test_real_startup_text_to_voice_and_voice_to_text(tmp_path, monkeypatch):
    audio = tone(tmp_path / "reply.mp3", 1).read_bytes()
    voice = tone(tmp_path / "note.ogg", 2).read_bytes()
    sent: list[tuple[str, str]] = []
    finished = asyncio.Event()
    user = {"id": ADMIN, "is_bot": False, "first_name": "A"}
    chat = {"id": ADMIN, "type": "private"}

    def message(number, **extra):
        return {"message_id": number, "date": int(time.time()), "chat": chat, "from": user, **extra}

    updates = [
        {"update_id": 1, "message": message(1, text="नमस्ते। This is a test.")},
        {"update_id": 2, "message": message(2, voice={"file_id": "v1", "file_unique_id": "u1",
                                                      "duration": 2, "file_size": len(voice)})},
    ]

    async def api(request):
        method = request.match_info["method"].lower()
        form = await request.post()
        if method == "getme":
            result = {name: False for name, spec in GetMe.__returning__.model_fields.items() if spec.is_required()}
            result.update(id=1, is_bot=True, first_name="T", username="t_bot")
        elif method == "getupdates":
            result = [updates.pop(0)] if updates else []
            await asyncio.sleep(0.2)
        elif method == "getfile":
            result = {"file_id": "v1", "file_unique_id": "u1", "file_path": "voice/note.ogg"}
        elif method in ("sendmessage", "editmessagetext"):
            sent.append((method, form.get("text", "")))
            result = message(100, text="x")
        elif method in ("sendaudio", "senddocument"):
            sent.append((method, "file"))
            key = "audio" if method == "sendaudio" else "document"
            result = message(101, **{key: {"file_id": "f", "file_unique_id": "f", "duration": 1}})
        else:
            result = True
        if sum("Processing completed" in text for _, text in sent) == 2:
            finished.set()
        return web.json_response({"ok": True, "result": result})

    async def download(_):
        return web.Response(body=voice)

    async def speech(_):
        return web.Response(body=audio)

    async def transcribe(request):
        await request.post()
        return web.json_response({"language": "en", "segments": [{"start": 0, "end": 1, "text": "Hi."}]})

    stored: list[str] = []          # database files committed to the fake GitHub repo

    async def github_repo(_):
        return web.json_response({"private": True})

    async def github_get(_):
        return web.Response(status=404)

    async def github_put(request):
        stored.append((await request.json())["content"])
        return web.json_response({}, status=201)

    app = web.Application()
    app.router.add_get("/repos/me/data", github_repo)
    app.router.add_get("/repos/me/data/contents/bot.db", github_get)
    app.router.add_put("/repos/me/data/contents/bot.db", github_put)
    app.router.add_post("/bot{token}/{method}", api)
    app.router.add_get("/file/bot{token}/{path:.*}", download)
    app.router.add_post("/v1/audio/speech", speech)
    app.router.add_post("/v1/audio/transcriptions", transcribe)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    url = f"http://127.0.0.1:{runner.addresses[0][1]}"

    monkeypatch.setattr("bot.GitHubBackup", partial(GitHubBackup, api=url))
    settings = make_settings(
        tmp_path, TELEGRAM_API_URL=url, TTS_PROVIDER="openai", OPENAI_TTS_API_KEY="k",
        OPENAI_TTS_BASE_URL=f"{url}/v1", STT_PROVIDER="openai", STT_API_KEY="k", STT_API_BASE_URL=f"{url}/v1",
        GITHUB_BACKUP_REPO="me/data", GITHUB_BACKUP_TOKEN="test-token")
    bot_task = asyncio.create_task(run(settings))
    waiter = asyncio.create_task(finished.wait())
    try:
        await asyncio.wait({bot_task, waiter}, timeout=30, return_when=asyncio.FIRST_COMPLETED)
        if bot_task.done():
            bot_task.result()
        assert finished.is_set(), sent
    finally:
        bot_task.cancel()
        waiter.cancel()
        await asyncio.gather(bot_task, waiter, return_exceptions=True)
        await runner.cleanup()
    methods = [method for method, _ in sent]
    assert "sendaudio" in methods and methods.count("senddocument") == 2   # MP3, TXT, SRT
    assert stored                      # database saved to GitHub during shutdown
