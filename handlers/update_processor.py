"""Параллельная обработка: документ одного пользователя не останавливает бота для остальных."""
import asyncio

from telegram.ext import BaseUpdateProcessor


class PerUserUpdateProcessor(BaseUpdateProcessor):
    """Разные пользователи — одновременно; сообщения одного — строго по очереди
    (иначе ответы анкеты перепутались бы между собой)."""

    def __init__(self, max_concurrent_updates: int = 256):
        super().__init__(max_concurrent_updates)
        self._locks: dict[int, asyncio.Lock] = {}
        self._waiting: dict[int, int] = {}

    async def do_process_update(self, update, coroutine):
        user = getattr(update, "effective_user", None)
        if user is None:
            await coroutine
            return
        lock = self._locks.setdefault(user.id, asyncio.Lock())
        self._waiting[user.id] = self._waiting.get(user.id, 0) + 1
        try:
            async with lock:
                await coroutine
        finally:
            self._waiting[user.id] -= 1
            if not self._waiting[user.id]:
                self._waiting.pop(user.id, None)
                self._locks.pop(user.id, None)

    async def initialize(self):
        pass

    async def shutdown(self):
        pass
