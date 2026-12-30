"""GitHub backup against a local stand-in for the GitHub contents API."""
import base64

import pytest
import pytest_asyncio
from aiohttp import web
from conftest import make_settings

from config import ConfigError
from database.db import Database
from database.repo import Repo
from services.storage.github_backup import BackupError, GitHubBackup, _blob_sha


@pytest_asyncio.fixture
async def github():
    state = {"private": True, "file": None, "commits": 0, "fail": False}

    async def repo(_):
        return web.json_response({"private": state["private"]})

    async def get(request):
        if state["fail"]:
            return web.Response(status=500)
        if state["file"] is None:
            return web.Response(status=404)
        if "raw" in request.headers["Accept"]:
            return web.Response(body=state["file"])
        return web.json_response({"sha": _blob_sha(state["file"])})

    async def put(request):
        body = await request.json()
        if state["file"] is not None and body.get("sha") != _blob_sha(state["file"]):
            return web.Response(status=409)
        state["file"] = base64.b64decode(body["content"])
        state["commits"] += 1
        return web.json_response({}, status=201)

    app = web.Application()
    app.router.add_get("/repos/me/data", repo)
    app.router.add_get("/repos/me/data/contents/bot.db", get)
    app.router.add_put("/repos/me/data/contents/bot.db", put)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 0).start()
    state["url"] = f"http://127.0.0.1:{runner.addresses[0][1]}"
    yield state
    await runner.cleanup()


async def test_data_survives_a_wiped_disk(tmp_path, github):
    path = tmp_path / "one" / "bot.db"
    backup = GitHubBackup("me/data", "t", path, github["url"])
    assert not await backup.restore()                 # first ever run
    db = Database(f"sqlite:///{path}")
    await db.connect()
    await Repo(db).set_status(42, "approved")
    assert await backup.upload()
    assert not await backup.upload()                  # unchanged: no new commit
    await Repo(db).set_status(43, "banned")
    assert await backup.upload() and github["commits"] == 2
    await db.close()

    fresh = tmp_path / "two" / "bot.db"
    assert await GitHubBackup("me/data", "t", fresh, github["url"]).restore()
    db = Database(f"sqlite:///{fresh}")
    await db.connect()
    assert (await Repo(db).get_user(42))["status"] == "approved"
    assert (await Repo(db).get_user(43))["status"] == "banned"
    await db.close()


async def test_refuses_public_repo_and_failed_download(tmp_path, github):
    backup = GitHubBackup("me/data", "t", tmp_path / "bot.db", github["url"])
    github["private"] = False
    with pytest.raises(BackupError, match="PUBLIC"):
        await backup.restore()
    github["private"], github["fail"] = True, True
    with pytest.raises(BackupError):
        await backup.restore()


def test_backup_settings(tmp_path):
    ok = make_settings(tmp_path, GITHUB_BACKUP_REPO="https://github.com/me/data.git",
                       GITHUB_BACKUP_TOKEN="secret-token")
    assert ok.github_backup_repo == "me/data" and "secret-token" not in repr(ok)
    with pytest.raises(ConfigError):
        make_settings(tmp_path, GITHUB_BACKUP_REPO="me/data")
