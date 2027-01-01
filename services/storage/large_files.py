"""Download files over 20 MB through MTProto (bots may fetch up to 2000 MB this way).

The cloud Bot API stops at 20 MB. Needs TELEGRAM_API_ID and TELEGRAM_API_HASH from my.telegram.org.
"""
from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from utils.errors import BotError

log = logging.getLogger(__name__)


def _telethon_client(api_id: int, api_hash: str):
    from telethon import TelegramClient
    from telethon.sessions import MemorySession
    return TelegramClient(MemorySession(), api_id, api_hash, receive_updates=False)


class LargeFileDownloader:
    def __init__(self, api_id: int, api_hash: str, bot_token: str, factory=_telethon_client):
        self._api_id, self._api_hash, self._token, self._factory = api_id, api_hash, bot_token, factory
        self._client = None
        self._lock = asyncio.Lock()

    async def _connect(self):
        """Log in only when the first large file arrives."""
        async with self._lock:
            if self._client is None:
                client = self._factory(self._api_id, self._api_hash)
                await client.start(bot_token=self._token)
                self._client = client
            return self._client

    async def download(self, chat_id: int, message_id: int, target: Path, max_bytes: int) -> None:
        try:
            client = await self._connect()
            # In private chats the Bot API message id is the same MTProto message id.
            message = await client.get_messages(None, ids=message_id)
            if message is None or not message.file or getattr(message.peer_id, "user_id", None) != chat_id:
                raise BotError("download", "message with the file was not found")
            if (message.file.size or 0) > max_bytes:
                raise BotError("file_too_large", limit=max_bytes // (1024 * 1024))
            if not await client.download_media(message, file=str(target)):
                raise BotError("download", "empty download")
        except (BotError, asyncio.CancelledError):
            raise
        except Exception as exc:  # Telethon raises many unrelated types
            log.error("large download failed: %s: %s", type(exc).__name__, exc)
            raise BotError("download", type(exc).__name__) from exc

    async def close(self) -> None:
        if self._client:
            await self._client.disconnect()
            self._client = None
