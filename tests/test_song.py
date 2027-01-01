import base64

from aiohttp import web
from conftest import FakeSTT, tone

from services.stt.gemini import GeminiSTT, parse_lines
from services.stt.manager import STTManager
from services.stt.transcript import to_lyrics


def test_lines_and_verses_are_kept():
    assert to_lyrics(parse_lines("एक\nदो\n\nतीन\n```")) == "एक\nदो\n\nतीन"
    assert parse_lines("[NONE]") == []


class Backup(FakeSTT):
    name = "openai"

    async def transcribe(self, path, language, duration):
        from services.stt.transcript import ChunkResult, Segment
        self.calls.append(path.name)
        return ChunkResult([Segment(5.0, 6.0, "backup line")], "hi")


async def run_song(tmp_path, settings, handler):
    app = web.Application(client_max_size=20_000_000)
    app.router.add_post("/x", handler)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 0).start()
    gemini = GeminiSTT("k", "m", 10)
    gemini.url = f"http://127.0.0.1:{runner.addresses[0][1]}/x"
    manager = STTManager(settings, {"openai": Backup(), "gemini": gemini}, retry_delay=0)
    try:
        audio = tone(tmp_path / "song.mp3", 90)
        normal = await manager.transcribe(audio, "auto", "openai", tmp_path)
        song = await manager.transcribe(audio, "auto", "openai", tmp_path, song=True)
        return normal, song
    finally:
        await runner.cleanup()


async def test_song_mode_uses_gemini_once_per_song(tmp_path, settings):
    seen = []

    async def handler(request):
        body = await request.json()
        seen.append(base64.b64decode(body["input"][1]["data"])[:4])
        return web.json_response({"steps": [{"type": "model_output",
                                             "content": [{"type": "text", "text": "पहली लाइन\nदूसरी लाइन"}]}]})

    normal, song = await run_song(tmp_path, settings, handler)
    assert normal.provider == "openai" and song.provider == "gemini"
    assert song.lyrics == "पहली लाइन\nदूसरी लाइन" and song.srt is None
    assert seen == [b"fLaC"]          # 90 seconds of song, a single request


async def test_song_falls_back_to_whisper(tmp_path, settings):
    async def handler(_):
        return web.Response(status=429, text="Please retry in 5h0m0s")

    _, song = await run_song(tmp_path, settings, handler)
    assert song.provider == "openai" and "backup line" in song.lyrics
