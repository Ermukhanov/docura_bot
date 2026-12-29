"""Качество всех документов: чужой ребёнок, «автоматты», подписи, повторы заголовка, вычитка."""
import asyncio, os, sys, unittest
from types import SimpleNamespace as NS
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from docx import Document
from handlers import doc_quality as q
from handlers.word_generator import generate_word

DB = [{"id": 1, "name": "Данияров Дамир", "class_name": "7 «А»"}, {"id": 2, "name": "Сериков Данияр", "class_name": "Ересек топ"},
      {"id": 3, "name": "Алиева Аружан", "class_name": "7Б"}]


def texts(content, title, doc_type, lang="kz", **kw):
    f = generate_word(content, title, registry_doc_type=doc_type, lang=lang, **kw)
    out = [p.text for p in Document(f).paragraphs if p.text.strip()]
    os.remove(f)
    return out


class StudentMatchTests(unittest.TestCase):
    def test_wrong_child_never_taken(self):
        self.assertIsNone(q.match_student("Данияр Сериков, ересек топ", DB[:1]))
        self.assertIsNone(q.match_student("Данияр", DB[:1]))
        self.assertIsNone(q.match_student("Данияр Ахметов", DB))
        self.assertIsNone(q.match_student("Арсен Тестов, старшая группа", [{"id": 9, "name": "Арсенов Тимур"}, {"id": 10, "name": "Арсен Касымов"}]))
        self.assertIsNone(q.match_student("", DB))

    def test_right_child(self):
        self.assertEqual(q.match_student("Данияр Сериков, ересек топ", DB)["id"], 2)
        self.assertEqual(q.match_student("Алиева", DB)["id"], 3)
        self.assertIsNone(q.match_student("Алиева", DB + [{"id": 4, "name": "Алиева Дана"}]))


class AutoTests(unittest.TestCase):
    def test_auto_word_never_reaches_model(self):
        from handlers import perspective_form as pf, cycle_form as cf
        for auto in ("автоматты", "Автоматически", "«автоматты»"):
            self.assertNotIn("автомат", q.explain_auto(auto).lower())
        prompt, _ = pf.build_prompt({"age_group": "ортаңғы топ", "month": "Қаңтар", "events": "автоматты", "source_text": "тақырыбы Қыс мезгілі"}, "kz")
        self.assertNotIn("автомат", prompt.lower())
        self.assertIn("Қыс мезгілі", prompt)
        self.assertNotIn("автомат", cf.build_prompt({"week_topic": "Қыс", "events": "автоматты"}, "Топ", "kz").lower())


class WordTests(unittest.TestCase):
    VAC = ("ӨТІНІШ\n\nБалабақша меңгерушісіне\nТәрбиеші:\nАты-жөні: ____\n\nӨТІНІШ\n\nМаған демалыс беруіңізді сұраймын.\n\n"
           "Күні: 29.12.2026\nТәрбиеші: ____ / ____ /\n\n⚠️ ЖИ көмегімен құрастырылды. Педагог тексерді: ____ (қолы/күні)")

    def test_application(self):
        t = texts(self.VAC, "Демалыс өтініші", "kg_vacation_request")
        self.assertEqual(sum("ӨТІНІШ" in x for x in t), 1)
        self.assertLess(t.index("Балабақша меңгерушісіне"), t.index("ӨТІНІШ"))
        self.assertFalse(any(x.startswith(("М.О.", "Басшы", "⚠️")) for x in t))
        self.assertEqual(sum("Күні" in x for x in t), 1)

    def test_one_signature_and_title(self):
        t = texts("ХАТ\n\nҚұрметті ата-аналар!\nМәтін.\n\nСыйластықпен,\nТәрбиеші: _____\n\n⚠️ ЖИ көмегімен құрастырылды. x", "Ата-аналарға хат", "kg_parent_letter")
        self.assertNotIn("ХАТ", t)
        self.assertEqual(sum(x.startswith(("Тәрбиеші:", "Педагог:")) for x in t), 1)
        self.assertNotIn("М.О.", t)

    def test_seal_only_where_needed(self):
        self.assertIn("М.О.", texts("Мәтін.", "Мінездеме", "kg_child_characteristic"))
        self.assertNotIn("М.О.", texts("Мәтін.", "Тақырыптық жоспар", "kg_thematic_plan"))

    def test_protocol_keeps_own_signatures(self):
        t = texts("Күн тәртібі.\n\nТөраға: ______\nХатшы: ______", "Хаттама", "parent_meeting_protocol")
        self.assertTrue(any(x.startswith("Төраға") for x in t))
        self.assertFalse(any(x.startswith("Басшы") for x in t))


class ProofTests(unittest.TestCase):
    def test_apply(self):
        text = "«Торғай» лепка жасау\nбиле р мен ойындар\nДанияр ай ішінде 3 рет келмеді.\n| Ойын | биле р |"
        text = q.fix_words(text, "kz")
        fixed = q.apply_fixes(text, [("биле р", "билер"), ("Данияр ай ішінде 3 рет келмеді.", ""), ("ойын", "X")])
        self.assertEqual(fixed, "«Торғай» мүсіндеу\nбилер мен ойындар\n| Ойын | билер |")
        self.assertEqual(q.fix_words("лепка", "ru"), "лепка")
        self.assertEqual(q.fix_words("Воспитатель мерекелік утренниктер туралы айтты", "kz"), "Тәрбиеші мерекелік ертеңгіліктер туралы айтты")

    def test_parse_rejects_bad(self):
        raw = '{"fixes": [{"wrong": "аб", "right": "x"}, {"wrong": "нет", "right": "' + "д" * 90 + '"}, {"wrong": "ошыбка", "right": "ошибка"}, {"wrong": 5}]}'
        self.assertEqual(q.parse_fixes(raw), [("ошыбка", "ошибка")])
        self.assertEqual(q.parse_fixes("не json"), [])

    def test_failure_is_silent(self):
        class C:
            class messages:
                @staticmethod
                async def create(**_):
                    raise RuntimeError("down")
        self.assertEqual(asyncio.run(q.find_fixes(C, "т", "ф", "kz", "kindergarten")), [])
        self.assertEqual(asyncio.run(q.observation_rows(C, {}, "kz", 12)), [])

    def test_observations(self):
        class C:
            class messages:
                @staticmethod
                async def create(**_):
                    return NS(content=[NS(text='{"physical": "Қимылы белсенді", "communication": "Сөйлеуі жақсы", "cognitive": ""}')])
        rows = asyncio.run(q.observation_rows(C, {"observations": "x"}, "kz", 12))
        self.assertEqual((len(rows), rows[0][0], rows[2]), (5, "Қимылы белсенді", ["", "", "", ""]))
        self.assertTrue(q.has_observations("сөйлеуі жақсы"))
        self.assertFalse(q.has_observations("пустой бланк"))


class SecondRoundTests(unittest.TestCase):
    """Ошибки, найденные при повторном чтении всех 18 документов 29.12.2026."""
    def test_next_week(self):
        import handlers.concierge as cc
        cls = next(v for v in vars(cc).values() if isinstance(v, type) and hasattr(v, "_prepare_answers"))
        h = cls.__new__(cls)
        task = lambda s: {"doc_type": "kindergarten_cycle_schedule", "answers": {"group": "Топ"}, "source_text": s}
        now, nxt = (h._prepare_answers(task(s), {}, "kz")["period"] for s in ("циклограмма керек", "келесі аптаға циклограмма керек"))
        self.assertEqual((now, nxt), (cc._week_period(), cc._week_period(1)))
        self.assertNotEqual(now, nxt)

    def test_signatures_inside_text(self):
        t = texts("Мінездеме берілді.\n\nТәрбиеші: ______\nБалабақша меңгерушісі: ______\nКүні: 29.12.2026 ж.\nМ.О.", "Тәрбиеленуші мінездемесі", "kg_child_characteristic")
        self.assertEqual(sum(x == "М.О." for x in t), 1)
        self.assertFalse(any("меңгерушісі" in x for x in t))
        v = texts("Балабақша меңгерушісіне\nАты-жөні: ____\n\nӨТІНІШ\n\nСұраймын.\nАты-жөні: ____\nКүні: 29.12.2026", "Демалыс өтініші", "kg_vacation_request")
        self.assertEqual(sum("Күні" in x for x in v), 1)
        self.assertEqual(sum(x.startswith("Аты-жөні") for x in v), 1)

    def test_repeated_titles(self):
        a = texts("ТӘРБИЕШІНІҢ АЙЛЫҚ ЕСЕБІ\nКезең: Желтоқсан", "Тәрбиеші есебі", "kg_monthly_report")
        self.assertEqual(a[:2], ["ТӘРБИЕШІ ЕСЕБІ", "Кезең: Желтоқсан"])
        b = texts("АКТ ОБСЛЕДОВАНИЯ ЖИЛИЩНО-БЫТОВЫХ УСЛОВИЙ\nАКТ\nобследования жилищно-бытовых условий воспитанника\nДата: 22.12.2026", "Акт обследования жилищно-бытовых условий", "housing_survey_act", "ru")
        self.assertEqual(b[1], "Дата: 22.12.2026")
        c = texts("СЦЕНАРИЙ\nТақырып: Наурыз\nСЦЕНАРИЙ\nКіріспе.", "Мереке сценарийі", "kg_matinee_script")
        self.assertIn("  СЦЕНАРИЙ", c)

    def test_emptied_section_gets_line(self):
        text = "ЕСЕП\nБАР\nМәтін.\nАТА-АНАЛАРМЕН ЖҰМЫС\nКеңес өтті.\nКЕЛМЕГЕН КҮНДЕР\n3 рет.\nМӘСЕЛЕЛЕР\nСуық болды."
        out = q.apply_fixes(text, [("Кеңес өтті.", ""), ("3 рет.", ""), ("Суық болды.", "")])
        self.assertEqual(out, f"ЕСЕП\nБАР\nМәтін.\nАТА-АНАЛАРМЕН ЖҰМЫС\n{q.BLANK_LINE}\nМӘСЕЛЕЛЕР\n{q.BLANK_LINE}")

    def test_cycle_group_and_repeats(self):
        from handlers import cycle_form as cf
        from handlers.word_generator import _add_kindergarten_cycle_schedule as add
        plan = cf.polish({"days": {k: ["Балаларды қабылдау. Әңгіме."] * 5 for k in cf.DAY_KEYS}, "gym": ""}, "04.01.2027–08.01.2027", "kz")
        self.assertEqual(plan["days"]["reception"][1], "Әңгіме.")
        d = Document()
        add(d, {"group": "ортаңғы топ, 3-4 жас", "period": "04.01.2027–08.01.2027", "week_topic": "Қыс", "grid": plan, "lang": "kz"})
        p = [x.text for x in d.paragraphs]
        self.assertIn("Топ: Ортаңғы топ", p)
        self.assertIn("Балалардың жасы: 3–4 жас", p)


if __name__ == "__main__":
    unittest.main()
