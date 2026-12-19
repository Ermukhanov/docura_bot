import json

from docx import Document

from handlers import perspective_form as pf
from handlers.word_generator import generate_word


def test_od_list_depends_on_age():
    assert pf.age_from_group("Ересек топ") == 4
    assert pf.age_from_group("Средняя группа (3-4 года)") == 3
    assert pf.age_from_group("Ясельная группа") == 1
    young = [k for k, _ in pf.od_for_age(1, "ru")]
    assert "math" not in young and "literacy" not in young
    assert "literacy" in [k for k, _ in pf.od_for_age(5, "ru")]


def test_parse_ai_requires_every_activity():
    ods = pf.od_for_age(3, "kz")
    good = {"tasks": {k: "Дамыту." for k, _ in ods}}
    assert pf.parse_ai("x" + json.dumps(good, ensure_ascii=False), ods) == good
    bad = {"tasks": {ods[0][0]: "Дамыту."}}
    assert pf.parse_ai(json.dumps(bad), ods) is None
    assert pf.school_year("Қаңтар 2027") == "2026-2027"
    assert pf.school_year("Октябрь 2026") == "2026-2027"


def test_perspective_document_follows_form():
    for lang, col in (("kz", "Ұйымдастырылған іс-әрекеттің міндеттері"), ("ru", "Задачи организованной деятельности")):
        ods = pf.od_for_age(4, lang)
        path = generate_word("", "План", "Педагог", perspective_data={
            "lang": lang, "age_group": "Ересек топ" if lang == "kz" else "Старшая группа", "month": "Январь 2027",
            "plan": {"tasks": {k: f"t-{k}" for k, _ in ods}}}, registry_doc_type="kg_perspective_plan", lang=lang)
        table = Document(path).tables[0]
        assert table.rows[0].cells[2].text == col
        assert len(table.rows) == 1 + len(ods)
        assert [r.cells[2].text for r in table.rows[1:]] == [f"t-{k}" for k, _ in ods]
