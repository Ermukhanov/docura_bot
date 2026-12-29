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
        self.assertEqual(list(cf.week_holidays("22.03.2027", "kz", t)), [0, 1])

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


if __name__ == "__main__":
    unittest.main()
