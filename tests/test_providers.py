import asyncio
import base64

import pytest
from aiohttp import web
from conftest import FakeSTT, FakeTTS, make_settings, tone

from database.repo import Preferences
from services.http import retry_delay_of
from services.stt.manager import STTManager
from services.stt.transcript import Segment, to_paragraphs
from services.tts.gemini import GeminiTTS
from services.tts.styles import PRESETS, instruction
from services.tts.manager import TTSManager, build_tts_providers
from utils.errors import BotError


async def serve(handler):
    app = web.Application()
    app.router.add_post("/x", handler)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 0).start()
    return runner, f"http://127.0.0.1:{runner.addresses[0][1]}/x"


async def test_gemini_request_and_audio(tmp_path, settings):
    wav = base64.b64encode(tone(tmp_path / "a.wav", 1).read_bytes()).decode()
    seen = {}

    async def handler(request):
        seen.update(await request.json(), key=request.headers["x-goog-api-key"])
        return web.json_response({"steps": [{"type": "model_output",
                                             "content": [{"type": "audio", "data": wav}]}]})

    runner, url = await serve(handler)
    provider = GeminiTTS("k", "gemini-3.8-flash-tts", 10)
    provider.url = url
    manager = TTSManager(settings, {"gemini": provider}, retry_delay=0)
    result = await manager.synthesize("आज मैं बहुत खुश हूँ!", Preferences(gender="male"), "gemini", tmp_path)
    await runner.cleanup()
    assert result.files[0].stat().st_size > 0 and seen["key"] == "k"
    assert seen["generation_config"]["speech_config"] == [{"voice": "Achird"}]
    assert "emotion" in seen["input"][0]["content"][0]["annotations"][0]["style"]


async def test_rejected_key_gives_clear_message(tmp_path, settings):
    async def handler(_):
        return web.Response(status=401, text="invalid api key")

    runner, url = await serve(handler)
    provider = GeminiTTS("wrong", "m", 10)
    provider.url = url
    with pytest.raises(BotError) as error:
        await TTSManager(settings, {"gemini": provider}, retry_delay=0).synthesize(
            "Hello.", Preferences(), "gemini", tmp_path)
    await runner.cleanup()
    assert error.value.code == "bad_key"


def test_provider_setup_mistakes_are_tolerated(tmp_path):
    settings = make_settings(tmp_path, STT_PROVIDER="", STT_API_KEY='"gsk_quoted"')
    assert settings.stt_provider == "openai" and settings.stt_api_key == "gsk_quoted"
    fake = FakeSTT()
    assert STTManager(settings, {"fake": fake}).chain("typo") == [fake]
    providers = build_tts_providers(make_settings(tmp_path, GEMINI_API_KEY="k"))
    assert providers["gemini"].available()
    assert settings.tts_fallbacks == ("edge",)


def test_song_lines_are_kept():
    lines = [Segment(0, 2, "first line"), Segment(2, 4, "second line"), Segment(8, 9, "third line"),
             Segment(9, 10, "fourth line")]
    assert to_paragraphs(lines) == "first line\nsecond line\n\nthird line\nfourth line"


def test_gemini_offers_male_and_female_voices_for_every_language():
    provider = GeminiTTS("k", "m", 10)
    voices = provider.voices("auto")
    assert {v.gender for v in voices} == {"female", "male"} and provider.multilingual
    assert provider.pick_voice("hi", "female").id == "Sulafat"
    assert provider.pick_voice("hi", "male").id == "Achird"
    assert all(len(f"voice:{v.id}".encode()) <= 64 for v in voices)


DAILY = ('{"error":{"message":"Rate limit exceeded (limit: 10 requests per day on Free Tier). '
         'Please retry in 6h34m45s or upgrade.","code":"too_many_requests"}}')


def test_retry_delay_is_read_from_the_message():
    assert retry_delay_of(None, DAILY) == 6 * 3600 + 34 * 60 + 45
    assert retry_delay_of("7", "nothing") == 7
    assert retry_delay_of(None, "try again in 500ms") == 0


async def test_daily_quota_falls_back_at_once_and_is_remembered(tmp_path, settings):
    asked = []

    async def handler(request):
        asked.append((await request.json())["model"])
        return web.Response(status=429, text=DAILY)

    runner, url = await serve(handler)
    gemini = GeminiTTS("k", "one,two", 10)
    gemini.url = url
    backup = FakeTTS()
    backup.name = "edge"
    manager = TTSManager(settings, {"gemini": gemini, "edge": backup}, retry_delay=60)
    for number in (1, 2):
        work = tmp_path / str(number)
        work.mkdir()
        result = await asyncio.wait_for(manager.synthesize("Hello.", Preferences(), "gemini", work), 20)
        assert result.provider == "edge"
    await runner.cleanup()
    assert asked == ["one", "two"]        # each model once, then not asked again


def test_speaking_styles():
    assert instruction("romantic") == PRESETS["romantic"][1]
    assert "धीमी और प्यारी" in instruction("धीमी   और प्यारी")
    assert instruction("") == PRESETS["sweet"][1]
    assert len(instruction("x" * 1000)) < 300
    assert all(len(f"style:{key}".encode()) <= 64 for key in PRESETS)
