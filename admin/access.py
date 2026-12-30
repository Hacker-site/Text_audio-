"""Who may use the bot: admin list, public/private mode, maintenance, bans."""
from __future__ import annotations

from database.repo import Repo


class AccessControl:
    ALLOWED = "allowed"
    BANNED = "banned"
    PRIVATE = "private"
    MAINTENANCE = "maintenance"

    def __init__(self, repo: Repo, admin_ids: frozenset[int], default_mode: str):
        self.repo, self.admin_ids, self.default_mode = repo, admin_ids, default_mode

    def is_admin(self, user_id: int) -> bool:
        return user_id in self.admin_ids

    async def mode(self) -> str:
        return await self.repo.get_setting("mode", self.default_mode)

    async def set_mode(self, mode: str) -> None:
        if mode not in ("public", "private"):
            raise ValueError(mode)
        await self.repo.set_setting("mode", mode)

    async def maintenance(self) -> bool:
        return await self.repo.get_setting("maintenance", "off") == "on"

    async def set_maintenance(self, enabled: bool) -> None:
        await self.repo.set_setting("maintenance", "on" if enabled else "off")

    async def check(self, user_id: int) -> str:
        if self.is_admin(user_id):
            return self.ALLOWED
        user = await self.repo.get_user(user_id)
        status = user["status"] if user else "pending"
        if status == "banned":
            return self.BANNED
        if await self.maintenance():
            return self.MAINTENANCE
        if await self.mode() == "private" and status != "approved":
            return self.PRIVATE
        return self.ALLOWED

    async def change_user(self, target: int, status: str) -> bool:
        """Admins cannot be banned or removed. Returns False if refused."""
        if self.is_admin(target):
            return False
        await self.repo.set_status(target, status)
        return True
