"""Заявка садика с сайта доходит владельцу и не теряется молча."""
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import bot
from database import Database
from handlers import leads


class LeadTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database()
        self.db.db_path = os.path.join(self.tmp.name, "t.db")
        await self.db.init()
        self.ctx = SimpleNamespace(user_data={}, args=[], bot=SimpleNamespace(send_message=AsyncMock()),
                                   application=SimpleNamespace(bot_data={"db": self.db, "anthropic_key": ""}))
        self.msg = SimpleNamespace(text="", reply_text=AsyncMock(), chat_id=7)
        self.up = SimpleNamespace(effective_message=self.msg, message=self.msg, callback_query=None,
                                  effective_user=SimpleNamespace(id=7, username="aigul", full_name="Айгуль", language_code="ru"))

    async def asyncTearDown(self):
        self.tmp.cleanup()

    async def test_new_head_leaves_request_without_onboarding(self):
        self.ctx.args = ["sadik"]
        await bot.cmd_start(self.up, self.ctx)
        self.assertEqual(self.ctx.user_data["step"], "lead_org")
        self.msg.text = "Балапан, Актобе, 12 педагогов, 87010000000"
        with patch.object(leads, "admin_ids", lambda: [1]):
            await bot._route_text(self.up, self.ctx)
        self.assertIn("Балапан", self.ctx.bot.send_message.call_args[0][1])
        self.assertIn("@aigul", self.ctx.bot.send_message.call_args[0][1])
        self.assertIsNone(self.ctx.user_data["step"])
        self.assertIn("заявка у нас", self.msg.reply_text.call_args[0][0])

    async def test_failed_delivery_is_not_called_success(self):
        self.ctx.user_data["step"] = "lead_org"
        self.msg.text = "Балапан, 87010000000"
        self.ctx.bot.send_message.side_effect = RuntimeError("blocked")
        with patch.object(leads, "admin_ids", lambda: [1]):
            await leads.handle_text(self.up, self.ctx, self.db)
        self.assertIn("не отправилась", self.msg.reply_text.call_args[0][0])
        self.assertEqual(self.ctx.user_data["step"], "lead_org")

    async def test_license_link_opens_checklist_for_guest(self):
        self.ctx.args = ["license"]
        await bot.cmd_start(self.up, self.ctx)
        kb = self.msg.reply_text.call_args[1]["reply_markup"].inline_keyboard
        data = [b.callback_data for r in kb for b in r]
        self.assertIn("lic_i_plans", data)
        self.assertNotIn("menu_main", data)
