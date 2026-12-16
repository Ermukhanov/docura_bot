"""Циклограмма: план от ИИ попадает в таблицу, пустые поля без «None»."""
import asyncio
import json
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from handlers.documents import cycle_grid_from_ai, cycle_grid_text, profile_missing  # noqa: E402


class FakeClient:
    def __init__(self, text):
        self.messages = types.SimpleNamespace(create=self._create)
        self.text = text

    async def _create(self, **kwargs):
        return types.SimpleNamespace(content=[types.SimpleNamespace(text=self.text)])


def _plan(n=5):
    from handlers.cycle_form import DAY_KEYS
    return {"days": {k: [f"{k}-{d}" for d in range(n)] for k in DAY_KEYS}, "gym": "«Аяз Ата» кешені"}


def test_grid_parsed_and_validated():
    plan = _plan()
    grid = asyncio.run(cycle_grid_from_ai(FakeClient("Жоспар:\n" + json.dumps(plan, ensure_ascii=False)), {"week_topic": "Қыс"}, {}, "kz"))
    assert grid == plan
    text = cycle_grid_text(grid, "kz")
    assert "Кестеге сәйкес ҰІӘ" in text and "Балалардың үйге қайтуы" in text
    # Неполный ответ ИИ отбрасывается
    bad = asyncio.run(cycle_grid_from_ai(FakeClient(json.dumps(_plan(3))), {}, {}, "ru"))
    assert bad is None


def test_cyclogram_document_follows_order_130_form():
    from docx import Document
    from handlers.cycle_form import ROWS
    from handlers.word_generator import generate_word
    for lang, routine, od in (("kz", "Күн тәртібінің үлгісі", "Кестеге сәйкес ҰІӘ"), ("ru", "Примерный режим дня", "ОД по расписанию")):
        path = generate_word("", "Циклограмма", "Педагог", cycle_data={
            "lang": lang, "organization": "Сад", "group": "Средняя 3-4", "period": "21-25.12", "week_topic": "Зима",
            "grid": _plan(),
        }, registry_doc_type="kindergarten_cycle_schedule", lang=lang)
        table = Document(path).tables[0]
        assert len(table.rows) == 1 + len(ROWS) == 24
        assert table.rows[0].cells[0].text == routine
        labels = [r.cells[0].text for r in table.rows[1:]]
        assert od in labels and "ОУД" not in " ".join(labels) and "ҰОҚ" not in " ".join(labels)
        od_row = table.rows[1 + labels.index(od)]
        assert [c.text for c in od_row.cells[1:]] == [f"od-{d}" for d in range(5)]
        lunch = table.rows[1 + [k for k, *_ in ROWS].index("lunch")]
        assert len({c._tc for c in lunch.cells[1:]}) == 1  # общая строка объединена на всю неделю


def test_profile_missing():
    assert profile_missing({"name": "None", "school": "Сад", "director": "Х"})
    assert not profile_missing({"name": "Айгуль", "school": "Сад №5", "director": "Сауле Б."})
