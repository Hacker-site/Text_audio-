"""Objects shared by handlers, injected by the dispatcher as `app`."""
from __future__ import annotations

from dataclasses import dataclass, field

from admin.access import AccessControl
from config import Settings
from database.repo import Repo
from services.storage.tempfiles import JobStorage
from services.stt.manager import STTManager
from services.tts.manager import TTSManager
from utils.security import RateLimiter
from workers.queue import JobQueue


@dataclass
class App:
    settings: Settings
    repo: Repo
    access: AccessControl
    storage: JobStorage
    tts: TTSManager
    stt: STTManager
    queue: JobQueue
    job_limiter: RateLimiter
    broadcasts: dict[int, tuple[int, int]] = field(default_factory=dict)  # admin -> (chat, message)

    async def tts_provider(self) -> str:
        return await self.repo.get_setting("tts_provider", self.settings.tts_provider)

    async def stt_provider(self) -> str:
        return await self.repo.get_setting("stt_provider", self.settings.stt_provider)
