"""Retry temporary failures with exponential backoff."""
from __future__ import annotations

import asyncio
import logging

from utils.errors import ProviderError

log = logging.getLogger(__name__)
MAX_WAIT = 300


async def retry(operation, attempts: int, timeout: float, base_delay: float = 2.0):
    last: ProviderError | None = None
    for attempt in range(1, attempts + 1):
        try:
            return await asyncio.wait_for(operation(), timeout)
        except asyncio.TimeoutError:
            last = ProviderError("network_timeout")
        except ProviderError as exc:
            last = exc
        log.warning("attempt %d/%d failed: %s", attempt, attempts, last)
        if attempt < attempts:
            # Honour the service's Retry-After, capped so one job cannot stall for hours.
            await asyncio.sleep(max(base_delay * 2 ** (attempt - 1), min(last.retry_after, MAX_WAIT)))
    raise last
