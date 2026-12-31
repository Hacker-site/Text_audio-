"""Shared HTTP error mapping for API providers."""
from __future__ import annotations

import asyncio
import re

import aiohttp

from utils.errors import PermanentProviderError, ProviderError
from utils.retry import MAX_WAIT


_WAIT_TEXT = re.compile(r"(?:retry|try again) in (?:(\d+)h)?(?:(\d+)m(?!s))?(?:([\d.]+)s)?", re.I)


def retry_delay_of(header: str | None, body: str) -> float:
    """Seconds the service asks us to wait, from the header or the error text."""
    try:
        seconds = float(header or 0)
    except ValueError:
        seconds = 0.0
    match = _WAIT_TEXT.search(body)
    if match:
        hours, minutes, rest = (float(x or 0) for x in match.groups())
        seconds = max(seconds, hours * 3600 + minutes * 60 + rest)
    return seconds


async def raise_for_status(response: aiohttp.ClientResponse) -> None:
    if response.status < 400:
        return
    body = (await response.text())[:300]
    detail = f"HTTP {response.status}: {body}"
    if response.status in (401, 403):
        raise PermanentProviderError("bad_key", detail)
    if response.status == 402 or (response.status == 429 and "quota" in body.lower()):
        raise PermanentProviderError("quota", detail)
    if response.status == 429:
        wait = retry_delay_of(response.headers.get("Retry-After"), body)
        # Waiting hours for a daily quota would hang the job: give up on this provider now.
        error_type = PermanentProviderError if wait > MAX_WAIT else ProviderError
        error = error_type("quota", detail)
        error.retry_after = wait
        raise error
    if response.status >= 500 or response.status == 408:
        raise ProviderError("api_failure", detail)
    raise PermanentProviderError("api_failure", detail)


async def post(url: str, timeout: float, *, as_json: bool, **kwargs):
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout)) as session:
            async with session.post(url, **kwargs) as response:
                await raise_for_status(response)
                return await (response.json(content_type=None) if as_json else response.read())
    except asyncio.TimeoutError as exc:
        raise ProviderError("network_timeout") from exc
    except (aiohttp.ClientError, ValueError) as exc:
        raise ProviderError("api_failure", type(exc).__name__) from exc
