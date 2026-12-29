"""Качество готового документа: вычитка языка, защита от выдумок, вид заявлений и подписи."""
import json
import os
import re

PROOF_MODEL = os.getenv("DOCURA_PROOF_MODEL", "claude-sonnet-5-6")

# ───────────────────────── «автоматически» ─────────────────────────
_AUTO = {"автоматически", "автоматты", "автоматты түрде", "automatic", "automatically", "авто", "по программе", "бағдарлама бойынша"}
AUTO_HINT = "пользователь не указал — подбери сам по теме, возрасту и сезону"


def is_auto(value) -> bool:
    return str(value or "").strip().strip(".!«»\"").casefold() in _AUTO


def explain_auto(value) -> str:
    """Казахское «автоматты» модель однажды приняла за тему «автомобили» — поэтому в промпт
    уходит понятная фраза, а не служебное слово."""
    return AUTO_HINT if is_auto(value) else str(value)


# ───────────────────────── поиск ребёнка в базе ─────────────────────────
def _name_tokens(text: str) -> list[str]:
    return [t for t in re.split(r"[^\w-]+", (text or "").casefold()) if len(t) > 1 and not t.isdigit()]


def match_student(hint: str, students: list[dict]) -> dict | None:
    """Только точное совпадение слов имени. «Данияр Сериков» ≠ «Данияров Дамир».
    Если назвали одно имя или фамилию — берём из базы, только когда подходит ровно один ребёнок."""
    said = _name_tokens(hint)
    first = _name_tokens(re.split(r"[,;(]", hint or "")[0])
    full = [s for s in students if _name_tokens(s.get("name")) and set(_name_tokens(s["name"])) <= set(said)
            and len(_name_tokens(s["name"])) > 1]
    if full:
        return full[0] if len(full) == 1 else None
    if not first:
        return None
    part = [s for s in students if set(first) <= set(_name_tokens(s.get("name")))]
    return part[0] if len(part) == 1 else None


# ───────────────────────── частые ошибки языка ─────────────────────────
KZ_WORDS = [
    (r"\bлепка жасау\b", "мүсіндеу"), (r"\bлепка\b", "мүсіндеу"), (r"\bкормушка(?=\s+(?:дайында|жаса|іл))", "жемсауыт"),
    (r"\bкормушка\b", "жемсауыт"), (r"\bколлективтік\b", "ұжымдық"), (r"\bаппликациясы\b", "жапсырмасы"),
    (r"\bстихі\b", "өлеңі"), (r"\bстих\b", "өлең"), (r"\bстихотворение\b", "өлең"),
    (r"\bЭксперименталды?ы:", "Тәжірибе:"), (r"\bэксперименталды?ы:", "тәжірибе:"), (r"\bрежимдік сәттер\b", "күн тәртібінің сәттері"),
    (r"\bзанятие(?:лерде|лерге)\b", "ұйымдастырылған іс-әрекеттерде"), (r"\bқимылдық ойын", "қимылды ойын"), (r"\bҚимылдық ойын", "Қимылды ойын"), (r"\bҚозғалмалы ойын\b", "Қимылды ойын"), (r"\bқозғалмалы ойын\b", "қимылды ойын"),
]


def fix_words(text: str, lang: str) -> str:
    if lang != "kz" or not text:
        return text
    for rx, good in KZ_WORDS:
        text = re.sub(rx, good, text)
    for bad, good in (("Лепка", "Мүсіндеу"), ("Воспитатель", "Тәрбиеші"), ("воспитатель", "тәрбиеші"), ("утренниктер", "ертеңгіліктер"), ("утренник", "ертеңгілік"),
                      ("Папка-жылжымалы", "Жылжымалы папка"), ("Фотовернисаж", "Фотокөрме"), ("Занятиелерде", "Ұйымдастырылған іс-әрекеттерде"), ("Кормушка", "Жемсауыт"), ("Коллективтік", "Ұжымдық")):
        text = re.sub(rf"\b{bad}\b", good, text)
    return text


# ───────────────────────── вычитка ─────────────────────────
PROOF_PROMPT = """Ты — строгий корректор официальных документов {who} Казахстана. Язык документа: {language}.
Документ пойдёт в печать, ошибок быть не должно. Найди в тексте:
1. Орфографические, грамматические ошибки, лишние пробелы внутри слов, несуществующие слова.
2. Слова другого языка{lang_note}.
3. Бессмысленные или неестественные выражения (слово не подходит по смыслу) — замени на то, как пишет грамотный педагог — носитель языка.
4. Факты, которых НЕТ в данных пользователя и которые нельзя придумывать: числа пропусков, оценки и проценты, ФИО, диагнозы, оценка поведения, посещаемость, санитарное состояние жилья, отопление, освещение, состав и статус семьи («неполная», где отец), состояние здоровья, прошедшие события. Для них "right" — пустая строка, а "wrong" — вся строка целиком или одно целое предложение с точкой на конце, если остальные предложения строки верны. Названия игр, песен, заданий, темы и задачи занятий — это НЕ выдумка, их не удаляй.
5. Противоречия с данными пользователя (другая группа, возраст, тема, дата, имя) — исправь по данным.

ДАННЫЕ ПОЛЬЗОВАТЕЛЯ:
{facts}

ДОКУМЕНТ:
{document}

Правила ответа: "wrong" — точная копия фрагмента из документа (от одного слова до одной строки, без переносов строк), "right" — исправленный вариант той же длины и структуры. Не переписывай стиль, не меняй то, что верно. Нет ошибок — пустой список.
Ответь ТОЛЬКО JSON: {{"fixes": [{{"wrong": "...", "right": "..."}}]}}"""


def parse_fixes(raw: str) -> list[tuple[str, str]]:
    start, end = (raw or "").find("{"), (raw or "").rfind("}")
    if start < 0 or end <= start:
        return []
    try:
        items = json.loads(raw[start:end + 1]).get("fixes")
    except Exception:
        return []
    out = []
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict) or not isinstance(it.get("wrong"), str) or not isinstance(it.get("right"), str):
            continue
        wrong, right = it["wrong"].strip(), it["right"].strip()
        if len(wrong) < 3 or wrong == right or "\n" in wrong or "\n" in right or wrong.count("|") != right.count("|") and right:
            continue
        if len(right) > len(wrong) * 2 + 40:
            continue  # это уже переписывание, а не исправление
        out.append((wrong, right))
    return out[:60]


def apply_fixes(text: str, fixes: list[tuple[str, str]]) -> str:
    """Замены только по точному совпадению целых слов. Удалить можно лишь строку целиком."""
    filled = _filled_headings(text)
    for wrong, right in fixes:
        if right:
            text = re.sub(rf"(?<!\w){re.escape(wrong)}(?!\w)", lambda _m, r=right: r, text)
        elif wrong.endswith((".", "!")) and "|" not in wrong and any(wrong in l and l.strip().lstrip("-•▸ ").strip() != wrong for l in text.split("\n")):
            # одно предложение внутри абзаца: только целиком, от конца предыдущего предложения
            text = re.sub(rf"(^|(?<=[.!?:]))[ \t]*{re.escape(wrong)}(?=\s|$)", "", text, flags=re.M)
        elif "|" not in wrong:
            text = "\n".join(l for l in text.split("\n") if l.strip().lstrip("-•▸ ").strip() != wrong.lstrip("-•▸ ").strip())
    return drop_empty_sections(text, filled - _filled_headings(text))


def _is_heading(line: str) -> bool:
    letters = [c for c in line if c.isalpha()]
    return len(letters) > 3 and "|" not in line and all(c == c.upper() for c in letters)


BLANK_LINE = "______________________________________________"


def _filled_headings(text: str) -> set[str]:
    """Заголовки, под которыми есть содержание."""
    lines = [l.strip() for l in text.split("\n") if l.strip() and not l.strip().startswith("⚠️")]
    return {a for a, b in zip(lines, lines[1:]) if _is_heading(a) and not _is_heading(b)}


def drop_empty_sections(text: str, emptied: set[str] = frozenset()) -> str:
    """Раздел, из которого убрали выдумку: пропуски — удаляем вместе с заголовком, остальное —
    оставляем строку, чтобы педагог вписал сам."""
    lines, out = text.split("\n"), []
    for i, line in enumerate(lines):
        rest = [l.strip() for l in lines[i + 1:] if l.strip() and not l.strip().startswith("⚠️")]
        empty = _is_heading(line.strip()) and bool("".join(out).strip()) and (not rest or _is_heading(rest[0]) and len(rest[0]) < 80)
        if empty and re.search(r"КЕЛМЕГЕН|ҚАТЫСПАҒАН|БОЛМАҒАН КҮНДЕР|ПОСЕЩАЕМОСТЬ|ПРОПУСК", line.upper()):
            continue
        out.append(line)
        if empty and line.strip() in emptied:
            out.append(BLANK_LINE)
    return "\n".join(out)


async def find_fixes(client, document: str, facts: str, lang: str, role: str) -> list[tuple[str, str]]:
    prompt = PROOF_PROMPT.format(
        who="детского сада" if role == "kindergarten" else "школы",
        language={"kz": "казахский", "en": "английский"}.get(lang, "русский"),
        lang_note=" (в казахском документе не должно быть русских слов: лепка → мүсіндеу, кормушка → жемсауыт; "
                  "международные термины и названия, данные пользователем, оставь)" if lang == "kz" else "",
        facts=(facts or "")[:4000], document=(document or "")[:24000])
    try:
        msg = await client.messages.create(model=PROOF_MODEL, max_tokens=8000, messages=[{"role": "user", "content": prompt}])
        raw = "".join(getattr(b, "text", "") or "" for b in (msg.content or []))
        if "fixes" not in raw or getattr(msg, "stop_reason", "") == "max_tokens":
            print(f"PROOF_BAD stop={getattr(msg, 'stop_reason', '')} len={len(raw)}")
        return parse_fixes(raw)
    except Exception as exc:  # вычитка — дополнительная проверка: без неё документ всё равно отдаём
        print(f"Proofread failed: {type(exc).__name__}: {exc}")
        return []


# ───────────────────────── заявления и подписи ─────────────────────────
APPLICATIONS = {"vacation_request", "kg_vacation_request", "explanation", "kg_explanation"}
FACT_DOCS = APPLICATIONS | {"housing_survey_act", "discipline_act", "parent_meeting_protocol", "characteristic", "kg_child_characteristic",
                            "kg_monthly_report", "absence_cert", "kg_absence_cert"}
STAFF_ONLY = {"parent_letter", "kg_parent_letter", "announcement", "kg_announcement", "lesson_summary", "kg_matinee_script",
              "school_holiday_script", "sor_soch", "sor_soch_analysis", "control_analysis"}
OWN_SIGNATURES = {"parent_meeting_protocol", "housing_survey_act", "discipline_act"}
WITH_SEAL = {"characteristic", "kg_child_characteristic", "absence_cert", "kg_absence_cert", "gratitude_letter"}

_APP_HEAD = re.compile(r"^(өтініш|демалыс өтініші|заявление|заявление на отпуск|түсініктеме хат|түсіндірме хат|түсініктеме|"
                       r"объяснительная записка|объяснительная|application|leave application|explanatory note)\.?$", re.I)


def split_application(content: str, title: str) -> tuple[list[str], str, list[str]]:
    """Шапка (кому, от кого) → заголовок → текст. Повторы заголовка убираем."""
    lines = [l.rstrip() for l in (content or "").split("\n")]
    heads = [i for i, l in enumerate(lines) if _APP_HEAD.match(l.strip())]
    if not heads:
        return [], title.upper(), [l for l in lines if l.strip()]
    last = heads[-1]
    top = [l.strip() for i, l in enumerate(lines[:last]) if l.strip() and i not in heads]
    body = [l.strip() for l in lines[last + 1:] if l.strip()]
    if not top:  # заголовок стоит первым, адресат — после него: это начало текста до первого предложения
        while body and len(body[0]) < 90 and not body[0].endswith(".") and len(top) < 5:
            top.append(body.pop(0))
    return top, lines[last].strip().upper(), body


# ───────────────────────── карта развития: наблюдения воспитателя ─────────────────────────
_NO_OBS = {"", "нет", "жоқ", "none", "no", "пустой", "бос", "blank", "empty", "пустой бланк", "бос бланк", "бос үлгі", "нужен пустой бланк"}
_AREAS = ("physical", "communication", "cognitive", "creative", "social")


def has_observations(value) -> bool:
    text = str(value or "").strip().casefold().rstrip(".!")
    return len(text) > 5 and text not in _NO_OBS and not is_auto(text)


async def observation_rows(client, answers: dict, lang: str, month: int) -> list[list[str]]:
    """Наблюдения одним сообщением → строки карты. Раньше они молча пропадали.
    Колонка — по времени года; уровень развития не выставляем, это решает педагог."""
    language = {"kz": "казахском", "en": "английском"}.get(lang, "русском")
    prompt = (f"Воспитатель детского сада дал наблюдения о ребёнке: «{answers.get('observations')}». Возраст: {answers.get('birth_year_age', '')}.\n"
              f"Разложи их по областям карты развития и к каждой добавь 1–2 подходящих занятия или игры для дальнейшего развития. Пиши на {language} языке, грамотно, до 200 символов на область.\n"
              "Если по области наблюдений НЕТ — пустая строка, ничего не придумывай. Уровень и баллы не ставь.\n"
              'Ответь ТОЛЬКО JSON: {"physical": "", "communication": "", "cognitive": "", "creative": "", "social": ""}')
    try:
        msg = await client.messages.create(model=PROOF_MODEL, max_tokens=1500, messages=[{"role": "user", "content": prompt}])
        raw = "".join(getattr(b, "text", "") or "" for b in (msg.content or []))
        data = json.loads(raw[raw.find("{"):raw.rfind("}") + 1])
    except Exception as exc:
        print(f"Observation rows failed: {type(exc).__name__}: {exc}")
        return []
    col = 1 if 1 <= month <= 5 else 2 if 6 <= month <= 8 else 0
    rows = []
    for area in _AREAS:
        cells = ["", "", "", ""]
        cells[col] = fix_words(str(data.get(area) or "").strip()[:400], lang)
        rows.append(cells)
    return rows if any(any(r) for r in rows) else []
