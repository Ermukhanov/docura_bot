from datetime import date

from handlers import cycle_form as cf
from handlers.doc_quality import apply_fixes
from handlers.word_generator import _strip_none_values


def test_transfers_match_ministry_calendar_2027():
    days = [d for d in (date(2027, 1, 1).toordinal() + i for i in range(365))]
    moved = [date.fromordinal(d) for d in days if (cf.holiday_name(date.fromordinal(d)) or ("",))[0].find("перенос") > 0]
    assert moved == [date(2027, 1, 4), date(2027, 3, 24), date(2027, 5, 3), date(2027, 5, 10)]


def test_first_week_of_january():
    free = cf.week_holidays("04.01.2027–08.01.2027", "kz")
    assert list(free) == [0, 3]


def test_constitution_day_is_in_march():
    assert cf.holiday_name(date(2027, 3, 15)) and not cf.holiday_name(date(2027, 8, 30))


def test_signature_with_date_and_seal_on_one_line_is_cut():
    text = "Текст документа.\nТәрбиеші: _____ / _____ /\nМеңгеруші: _____ / _____ /\nКүні: 29.12.2026 ж." + " " * 40 + "М.О."
    assert _strip_none_values(text) == "Текст документа."


def test_invented_sentence_is_removed_and_neighbours_stay():
    text = "Условия: 2 комнаты. Сырости не выявлено. Есть стол."
    assert apply_fixes(text, [("Сырости не выявлено.", "")]) == "Условия: 2 комнаты. Есть стол."
    assert apply_fixes(text, [("не выявлено.", "")]) == text


def test_group_leader_line_is_a_signature():
    assert _strip_none_values("Мәтін.\nТәрбиеші: ____________\nТоп жетекшісі: ____________") == "Мәтін."
