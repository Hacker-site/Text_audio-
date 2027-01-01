"""Stop a free Render service from sleeping by requesting its own public URL.

Render sets RENDER_EXTERNAL_URL automatically. This cannot revive a stopped service;
that is what the external checks are for.
"""
from __future__ import annotations

import asyncio
import logging

import aiohttp

log = logging.getLogger(__name__)
INTERVAL_SECONDS = 300


async def ping(url: str) -> bool:
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as session:
            async with session.get(url) as response:
                if response.status == 200:
                    return True
                log.warning("keep-alive check got HTTP %s", response.status)
    except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
        log.warning("keep-alive check failed: %s", type(exc).__name__)
    return False


async def keep_awake(base_url: str, interval: float = INTERVAL_SECONDS) -> None:
    url = base_url.rstrip("/") + "/health"
    log.info("keep-alive: checking %s every %d seconds", url, interval)
    while True:
        await asyncio.sleep(interval)
        await ping(url)
