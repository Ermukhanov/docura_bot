"""Качество циклограммы: праздники, группа, чистый казахский."""
import os, sys, unittest
from datetime import date
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from handlers import cycle_form as cf


class CycleQualityTests(unittest.TestCase):
    def test_monday(self):
        t = date(2026, 12, 29)
        self.assertEqual(cf.week_monday("28.12.2026–03.01.2027", t), date(2026, 12, 28))
        self.assertEqual(cf.week_monday("11–15 қаңтар", t), date(2027, 1, 11))
        self.assertEqual(cf.week_monday("с 4 по 8 января 2027", t), date(2027, 1, 4))
        self.assertEqual(cf.week_monday("12.01", t), date(2027, 1, 11))
        self.assertIsNone(cf.week_monday("келесі апта", t))
        self.assertIsNone(cf.week_monday("31.02.2027", t))

    def test_holidays(self):
        t = date(2026, 12, 29)
        self.assertEqual(list(cf.week_holidays("28.12.2026–03.01.2027", "kz", t)), [4])
        self.assertIn("01.01", cf.week_holidays("28.12.2026–03.01.2027", "ru", t)[4])
        self.assertEqual(cf.week_holidays("11–15 қаңтар", "kz", t), {})
        self.assertEqual(list(cf.week_holidays("22.03.2027", "kz", t)), [0, 1, 2])

    def test_group(self):
        self.assertEqual(cf.clean_group("Ортаңғы чат", "kz"), "Ортаңғы топ")
        self.assertEqual(cf.clean_group("средняя", "kz"), "Ортаңғы топ")
        self.assertEqual(cf.clean_group("Ортаңғы топ", "ru"), "Средняя группа")
        for same in ("«Балапан» ортаңғы топ", "Ересек топ, 4-5 жас", "Күншуақ", "________________", ""):
            self.assertEqual(cf.clean_group(same, "kz"), same)

    def test_polish(self):
        plan = {"days": {k: ["Лепка. «Қыс» стихі айту."] * 5 for k in cf.DAY_KEYS}, "gym": "x"}
        out = cf.polish(plan, "28.12.2026–03.01.2027", "kz")
        self.assertEqual(out["days"]["od"][0], "Мүсіндеу. «Қыс» өлеңі айту.")
        self.assertTrue(out["days"]["od"][4].startswith("Мереке күні"))
        self.assertIsNone(cf.polish(None, "", "kz"))
        self.assertIn("Мүсіндеу", cf.build_prompt({"week_topic": "Қыс"}, "Ортаңғы топ", "kz"))
        self.assertIn("лепка", cf.build_prompt({"week_topic": "Зима"}, "Средняя", "ru"))

    def test_age_and_period(self):
        self.assertEqual(cf.age_text("средняя группа, 3-4 года", "kz"), "3–4 жас")
        self.assertEqual(cf.age_text("4 жас", "ru"), "4 года")
        self.assertEqual(cf.age_text("5–6", "ru"), "5–6 лет")
        for none in ("Ортаңғы топ", "№3 топ", "", None):
            self.assertEqual(cf.age_text(none, "kz"), "")
        t = date(2026, 12, 29)
        self.assertEqual(cf.period_text("келесі апта", t), "04.01.2027–08.01.2027")
        self.assertEqual(cf.period_text("текущая неделя", t), "28.12.2026–01.01.2027")
        self.assertEqual(cf.period_text("11–15 қаңтар", t), "11–15 қаңтар")

    def test_word_holiday_column(self):
        from docx import Document
        from handlers.word_generator import _add_kindergarten_cycle_schedule as add
        plan = {"days": {k: ["Ойын."] * 5 for k in cf.DAY_KEYS}, "gym": ""}
        for period, free in (("28.12.2026–03.01.2027", {5}), ("04.01.2027–08.01.2027", {1, 4}), ("22.03.2027", {1, 2, 3}), ("11.01.2027", set())):
            d = Document()
            add(d, {"group": "Ортаңғы чат", "age": "3-4", "period": period, "week_topic": "Қыс", "grid": plan, "lang": "kz"})
            self.assertIn("Балалардың жасы: 3–4 жас", [p.text for p in d.paragraphs])
            self.assertEqual(len(d.tables[0].rows), 1 + len(cf.ROWS))
            for row in d.tables[0].rows[1:]:
                for c in range(1, 6):
                    self.assertEqual("Мереке күні" in row.cells[c].text, c in free, (period, c, row.cells[0].text))

    def test_age_asked_once(self):
        from handlers.concierge import SPECIAL_FIELDS
        import handlers.concierge as cc
        cls = next(v for v in vars(cc).values() if isinstance(v, type) and hasattr(v, "_missing"))
        h = cls.__new__(cls)
        fields = [{"key": f["key"], "label": f["key"], "hint": "", "optional": f["optional"]} for f in SPECIAL_FIELDS["kindergarten_cycle_schedule"]]
        task = {"doc_type": "kindergarten_cycle_schedule", "doc_name": "x", "answers": {}}
        keys = lambda: [f["key"] for f in h._missing(task, fields, {})]
        self.assertEqual(keys(), ["group", "week_topic"])
        task["answers"] = {"group": "Ортаңғы топ, 3–4 жас", "week_topic": "Қыс"}
        self.assertEqual(keys(), [])
        task["answers"]["group"] = "Ортаңғы топ"
        self.assertEqual(keys(), ["age"])
        h._missing_message(task, h._missing(task, fields, {}), False, "kz")
        self.assertEqual(keys(), [])


if __name__ == "__main__":
    unittest.main()
