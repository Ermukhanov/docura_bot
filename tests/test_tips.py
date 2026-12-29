from handlers.tips import next_tip


def test_each_tip_once_and_translated():
    kg = {"role": "kindergarten"}
    ru = [next_tip(kg, "ru", n) for n in range(1, 6)]
    kz = [next_tip(kg, "kz", n) for n in range(1, 6)]
    assert len({t[0] for t in ru}) == 5
    assert all(a[0] != b[0] and a[2] == b[2] for a, b in zip(ru, kz))
    assert next_tip(kg, "ru", 0) is None and next_tip(kg, "ru", 6) is None


def test_kindergarten_tips_have_no_school_words():
    text = " ".join(next_tip({"role": "kindergarten"}, "ru", n)[0] for n in range(1, 6))
    assert "класс" not in text and "урок" not in text
