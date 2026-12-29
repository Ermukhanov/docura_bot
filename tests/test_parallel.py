"""Разные пользователи не ждут друг друга, сообщения одного идут по порядку."""
import asyncio, os, sys, unittest
from types import SimpleNamespace as NS
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from telegram.ext import Application
from handlers.update_processor import PerUserUpdateProcessor


class ParallelTests(unittest.IsolatedAsyncioTestCase):
    async def test_users_parallel_and_ordered(self):
        p, log = PerUserUpdateProcessor(), []
        async def job(name, delay):
            log.append("start " + name)
            await asyncio.sleep(delay)
            log.append("end " + name)
        u = lambda i: NS(effective_user=NS(id=i))
        await asyncio.gather(p.process_update(u(1), job("a1", .05)), p.process_update(u(1), job("a2", 0)), p.process_update(u(2), job("b", 0)))
        self.assertLess(log.index("end b"), log.index("end a1"))
        self.assertLess(log.index("end a1"), log.index("start a2"))
        self.assertEqual((p._locks, p._waiting), ({}, {}))

    async def test_error_releases_user(self):
        p = PerUserUpdateProcessor()
        async def bad():
            raise RuntimeError("x")
        async def good():
            return None
        with self.assertRaises(RuntimeError):
            await p.process_update(NS(effective_user=NS(id=1)), bad())
        await asyncio.wait_for(p.process_update(NS(effective_user=NS(id=1)), good()), 1)
        self.assertEqual(p._locks, {})

    def test_builder_accepts(self):
        app = Application.builder().token("1:a").updater(None).concurrent_updates(PerUserUpdateProcessor()).build()
        self.assertGreater(app.concurrent_updates, 1)
