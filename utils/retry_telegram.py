"""Retry Telegram calls on flood control and network errors."""
from __future__ import annotations

import asyncio

from aiogram.exceptions import TelegramNetworkError, TelegramRetryAfter, TelegramServerError


async def with_retry(operation, attempts: int = 3):
    for attempt in range(1, attempts + 1):
        try:
            return await operation()
        except TelegramRetryAfter as exc:
            if attempt == attempts:
                raise
            await asyncio.sleep(exc.retry_after + 1)
        except (TelegramNetworkError, TelegramServerError):
            if attempt == attempts:
                raise
            await asyncio.sleep(2 ** attempt)
