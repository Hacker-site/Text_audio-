"""Runs only when TEST_POSTGRES_URL points at a disposable database."""
import os

import pytest

from database.db import Database
from database.repo import Preferences, Repo

URL = os.environ.get("TEST_POSTGRES_URL", "")


@pytest.mark.skipif(not URL, reason="TEST_POSTGRES_URL not set")
async def test_repository_on_postgres():
    db = Database(URL)
    await db.connect()
    repo = Repo(db)
    try:
        await repo.touch_user(5_000_000_000, "u", "U")
        await repo.set_status(5_000_000_000, "approved")
        await repo.set_setting("mode", "public")
        await repo.set_setting("mode", "private")
        assert await repo.get_setting("mode", "x") == "private"
        await repo.save_prefs(5_000_000_000, Preferences(speed=10))
        assert (await repo.get_prefs(5_000_000_000)).speed == 10
        job = await repo.create_job(5_000_000_000, 1, "tts", {"a": 1})
        assert await repo.start_job(job) == 1
        await repo.set_job(job, "done")
        assert await repo.active_job_count() == 0
        await repo.add_file(5_000_000_000, "a.mp3", "f")
        assert len(await repo.list_files(5_000_000_000)) == 1
        assert (await repo.stats())["approved"] >= 1
        assert len(await repo.list_users()) >= 1
        await repo.purge_old_jobs(0)
    finally:
        await db.close()
