import asyncio

from aiohttp import web
from conftest import make_settings

from utils.keepalive import keep_awake, ping


async def test_bot_checks_its_own_address():
    hits = []

    async def health(_):
        hits.append(1)
        return web.json_response({"status": "ok"})

    app = web.Application()
    app.router.add_get("/health", health)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 0).start()
    url = f"http://127.0.0.1:{runner.addresses[0][1]}"
    task = asyncio.create_task(keep_awake(url + "/", interval=0.05))
    await asyncio.sleep(0.4)
    task.cancel()
    await runner.cleanup()
    assert len(hits) >= 2
    assert not await ping(url + "/health")     # server gone: reported, no crash


def test_render_address_is_used(tmp_path):
    assert make_settings(tmp_path, RENDER_EXTERNAL_URL="https://x.onrender.com").keepalive_url
    assert make_settings(tmp_path).keepalive_url == ""
