"""Раздел заведующей: чек-лист лицензии, расчёт кадров, отчёт Word."""
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from docx import Document
from database import Database
from handlers.license_check import ITEMS, LicenseCheckHandler, build_report, staff_result
from handlers.main_menu import MainMenuHandler


class LicenseTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database()
        self.db.db_path = os.path.join(self.tmp.name, "t.db")
        await self.db.init()
        await self.db.upsert_user(1, {"lang": "ru", "role": "kindergarten"})
        self.h = LicenseCheckHandler(self.db)
        self.ctx = SimpleNamespace(user_data={})

    async def asyncTearDown(self):
        self.tmp.cleanup()

    async def press(self, data, uid=1):
        q = SimpleNamespace(data=data, answer=AsyncMock(), edit_message_text=AsyncMock(),
                            message=SimpleNamespace(reply_document=AsyncMock()))
        await self.h.callback(SimpleNamespace(callback_query=q, effective_user=SimpleNamespace(id=uid)), self.ctx)
        return q

    async def say(self, text):
        m = SimpleNamespace(text=text, reply_text=AsyncMock())
        await self.h.handle_text(SimpleNamespace(effective_message=m, effective_user=SimpleNamespace(id=1)), self.ctx)
        return m.reply_text.call_args[0][0]

    def test_staff_math(self):
        self.assertEqual((staff_result(10, 7, 1)["need_main"], staff_result(10, 7, 1)["need_cat"]), (1, 1))
        self.assertEqual((staff_result(20, 15, 4)["need_main"], staff_result(20, 15, 4)["need_cat"]), (0, 0))
        for bad in ((0, 0, 0), (5, 6, 1), (5, 1, 6)):
            with self.assertRaises(ValueError):
                staff_result(*bad)

    def test_items_cover_order_points_and_both_languages(self):
        self.assertEqual([i[1] for i in ITEMS], list(range(73, 83)))
        for key, _n, tx in ITEMS:
            for lang in ("ru", "kz"):
                self.assertTrue(all(tx[lang][:3]), (key, lang))
            for s in ("ok", "wip", "no"):
                self.assertLessEqual(len(f"lic_s_{key}_{s}".encode()), 64)

    async def test_marks_are_saved_and_walk_to_next(self):
        q = await self.press("lic_s_plans_ok")
        self.assertIn("Педагоги", q.edit_message_text.call_args[0][0])
        for key, _n, _t in ITEMS[1:]:
            q = await self.press(f"lic_s_{key}_no")
        self.assertIn("Готово: 1 из 10", q.edit_message_text.call_args[0][0])
        self.assertEqual((await self.db.get_license_state(2))["items"], {})  # чужие отметки не видны
        self.assertEqual((await self.db.get_license_state(1))["items"]["food"], "no")

    async def test_bad_callback_changes_nothing(self):
        await self.press("lic_s_nope_ok")
        await self.press("lic_i_nope")
        self.assertEqual((await self.db.get_license_state(1))["items"], {})

    async def test_staff_dialog(self):
        await self.press("lic_staff")
        self.assertEqual(self.ctx.user_data["step"], "lic_staff")
        self.assertIn("три числа", await self.say("десять"))
        self.assertEqual(self.ctx.user_data["step"], "lic_staff")
        self.assertIn("80%", await self.say("10, 8 и 1"))
        self.assertIsNone(self.ctx.user_data["step"])
        self.assertEqual((await self.db.get_license_state(1))["staff"]["need_cat"], 1)

    async def test_report_sent_and_readable(self):
        await self.press("lic_s_food_wip")
        q = await self.press("lic_report")
        q.message.reply_document.assert_awaited_once()
        for lang, word in (("ru", "В работе"), ("kz", "Жасалуда")):
            path = build_report({"items": {"food": "wip"}, "staff": staff_result(10, 8, 1)}, lang, "Балапан", "")
            doc = Document(path)
            os.remove(path)
            self.assertEqual(len(doc.tables[0].rows), 11)
            self.assertEqual(doc.tables[0].rows[5].cells[3].text, word)

    def test_menu_button_only_for_kindergarten(self):
        m = MainMenuHandler(None)
        has = lambda kg: any(b.callback_data == "lic_list" for r in m._main_keyboard("ru", kg) for b in r)
        self.assertTrue(has(True))
        self.assertFalse(has(False))
