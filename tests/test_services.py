import pytest
from conftest import FakeSTT, FakeTTS, make_settings, tone, tones_with_pauses

from database.repo import Preferences
from services.audio import ffmpeg
from services.stt.manager import STTManager
from services.tts.manager import TTSManager
from utils.errors import BotError, PermanentProviderError, ProviderError

LONG = " ".join(f"Sentence number {i}." for i in range(60))


async def test_text_to_voice_long_text(tmp_path, settings):
    fake = FakeTTS()
    manager = TTSManager(settings, {"fake": fake}, retry_delay=0)
    result = await manager.synthesize(LONG, Preferences(), "fake", tmp_path)
    assert result.chunks > 1
    assert "".join(LONG.split()) == "".join("".join(sorted(fake.calls, key=LONG.index)).split())
    assert await ffmpeg.probe_duration(result.files[0]) == pytest.approx(0.5 * result.chunks, abs=0.3)


async def test_tts_retries_then_reuses_finished_chunks(tmp_path, settings):
    fake = FakeTTS(fail_times=2, error=ProviderError())
    manager = TTSManager(settings, {"fake": fake}, retry_delay=0)
    first = await manager.synthesize(LONG, Preferences(), "fake", tmp_path)
    calls = len(fake.calls)
    assert calls == first.chunks
    await manager.synthesize(LONG, Preferences(), "fake", tmp_path)
    assert len(fake.calls) == calls


async def test_tts_fallback_and_quota(tmp_path):
    settings = make_settings(tmp_path, TTS_FALLBACK_PROVIDERS="backup")
    broken = FakeTTS(fail_times=10_000, error=PermanentProviderError("quota"))
    backup = FakeTTS()
    manager = TTSManager(settings, {"fake": broken, "backup": backup}, retry_delay=0)
    await manager.synthesize("Hello there.", Preferences(), "fake", tmp_path)
    assert backup.calls == ["Hello there."]
    alone = TTSManager(settings, {"fake": broken}, retry_delay=0)
    with pytest.raises(BotError) as error:
        await alone.synthesize("Different text.", Preferences(), "fake", tmp_path)
    assert error.value.code == "quota"


async def test_tts_rejects_empty_and_too_long(tmp_path):
    manager = TTSManager(make_settings(tmp_path, MAX_TTS_CHARS=10), {"fake": FakeTTS()})
    for text, code in (("  ", "empty_text"), ("x" * 11, "text_too_long")):
        with pytest.raises(BotError) as error:
            await manager.synthesize(text, Preferences(), "fake", tmp_path)
        assert error.value.code == code


async def test_long_audio_is_chunked_and_merged_in_order(tmp_path):
    settings = make_settings(tmp_path, STT_CHUNK_SECONDS=10)
    fake = FakeSTT()
    manager = STTManager(settings, {"fake": fake}, retry_delay=0)
    audio = tones_with_pauses(tmp_path / "long.wav", 8)      # 40 seconds
    result = await manager.transcribe(audio, "auto", "fake", tmp_path)
    assert len(fake.calls) >= 4
    words = result.text.split()
    numbers = [int(w.strip(".")) for w in words if w.strip(".").isdigit()]
    assert numbers == list(range(len(fake.calls)))
    assert result.srt and result.duration == pytest.approx(40, abs=0.2)


@pytest.mark.parametrize("ext", ["mp3", "wav", "m4a", "ogg", "opus", "flac"])
async def test_supported_audio_formats(tmp_path, settings, ext):
    manager = STTManager(settings, {"fake": FakeSTT()})
    work = tmp_path / "work"
    work.mkdir()

    class Simple(FakeSTT):
        async def transcribe(self, path, language, duration):
            from services.stt.transcript import ChunkResult, Segment
            return ChunkResult([Segment(0, 1, "ok")], "en")

    manager.providers = {"fake": Simple()}
    result = await manager.transcribe(tone(tmp_path / f"a.{ext}", 2), "en", "fake", work)
    assert result.text == "ok"


async def test_audio_limit_and_missing_provider(tmp_path):
    settings = make_settings(tmp_path, MAX_AUDIO_MINUTES=1)
    audio = tone(tmp_path / "a.wav", 70)
    with pytest.raises(BotError) as error:
        await STTManager(settings, {"fake": FakeSTT()}).transcribe(audio, "auto", "fake", tmp_path)
    assert error.value.code == "audio_too_long"
    with pytest.raises(BotError) as error:
        await STTManager(settings, {}).transcribe(audio, "auto", "fake", tmp_path)
    assert error.value.code == "provider_unavailable"
