"""Shared HTTP error mapping for API providers."""
from __future__ import annotations

import asyncio

import aiohttp

from utils.errors import PermanentProviderError, ProviderError


async def raise_for_status(response: aiohttp.ClientResponse) -> None:
    if response.status < 400:
        return
    body = (await response.text())[:300]
    detail = f"HTTP {response.status}: {body}"
    if response.status in (401, 403):
        raise PermanentProviderError("provider_unavailable", detail)
    if response.status == 402 or (response.status == 429 and "quota" in body.lower()):
        raise PermanentProviderError("quota", detail)
    if response.status == 429:
        error = ProviderError("quota", detail)
        try:
            error.retry_after = float(response.headers.get("Retry-After", 0))
        except ValueError:
            pass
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
