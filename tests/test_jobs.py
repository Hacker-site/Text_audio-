"""Queue and end-to-end job processing with a fake Telegram."""
import asyncio
from dataclasses import asdict

import pytest
from conftest import FakeBot, FakeSTT, FakeTTS, tone

from database.repo import Preferences
from services.storage.tempfiles import JobStorage
from services.stt.manager import STTManager
from services.tts.manager import TTSManager
from utils.errors import BotError
from workers.processors import Processor
from workers.queue import JobQueue


def build(repo, settings, bot, processor=None, per_user=2, timeout=60):
    storage = JobStorage(settings.jobs_dir)
    real = Processor(bot, settings, repo, storage, TTSManager(settings, {"fake": FakeTTS()}),
                     STTManager(settings, {"fake": FakeSTT()}))
    queue = JobQueue(repo, storage, processor or real, real.notify_error, 1, 10, per_user, timeout)
    return queue, storage


def payload(**extra):
    return {"prefs": asdict(Preferences()), "provider": "fake", "status_message_id": 1, **extra}


async def test_end_to_end_tts_and_stt(repo, settings, tmp_path):
    await repo.touch_user(1, "u", "U")
    bot = FakeBot({"txt": "Hello. This is a file.".encode(),
                   "wav": tone(tmp_path / "a.wav", 2).read_bytes()})
    queue, storage = build(repo, settings, bot)
    await queue.start()
    first = await queue.submit(1, 1, "tts", payload(file_id="txt", name="book"))
    second = await queue.submit(1, 1, "stt", payload(file_id="wav", ext=".wav", name="talk"))
    await asyncio.wait_for(queue.join(), 60)
    await queue.stop()
    assert (await repo.get_job(first))["status"] == "done", bot.edits
    assert (await repo.get_job(second))["status"] == "done", bot.edits
    assert ("audio", "book.mp3") in bot.sent
    assert ("document", "talk.txt") in bot.sent and ("document", "talk.srt") in bot.sent
    assert list(storage.root.iterdir()) == []          # temporary files removed
    assert len(await repo.list_files(1)) == 3


async def test_failure_is_reported_in_both_languages(repo, settings):
    bot = FakeBot({"bad": b"\xff\xfe\x00"})
    queue, _ = build(repo, settings, bot)
    await queue.start()
    job = await queue.submit(1, 1, "tts", payload(file_id="bad", name="x"))
    await asyncio.wait_for(queue.join(), 30)
    await queue.stop()
    assert (await repo.get_job(job))["status"] == "failed"
    assert bot.edits[-1].count("❌") == 2


async def test_limits_cancel_and_timeout(repo, settings):
    async def slow(job):
        await asyncio.sleep(30)

    bot = FakeBot()
    queue, _ = build(repo, settings, bot, processor=slow, per_user=1, timeout=1)
    await queue.start()
    job = await queue.submit(1, 1, "tts", payload())
    with pytest.raises(BotError):
        await queue.submit(1, 1, "tts", payload())
    assert not await queue.cancel(job, user_id=2)      # someone else's job
    assert await queue.cancel(job, user_id=1)
    late = await queue.submit(2, 2, "tts", payload())
    await asyncio.wait_for(queue.join(), 30)
    await queue.stop()
    assert (await repo.get_job(job))["status"] == "cancelled"
    assert (await repo.get_job(late))["status"] == "failed"


async def test_interrupted_job_resumes_after_restart(repo, settings):
    started = asyncio.Event()

    async def hang(job):
        started.set()
        await asyncio.sleep(30)

    async def ok(job):
        pass

    queue, _ = build(repo, settings, FakeBot(), processor=hang)
    await queue.start()
    job = await queue.submit(1, 1, "tts", payload())
    await asyncio.wait_for(started.wait(), 5)
    await queue.stop()
    assert (await repo.get_job(job))["status"] == "running"
    queue, _ = build(repo, settings, FakeBot(), processor=ok)
    await queue.start()
    await asyncio.wait_for(queue.join(), 5)
    await queue.stop()
    assert (await repo.get_job(job))["status"] == "done"
