"""Перспективный план организованной деятельности — по форме приказа МП РК №130:
«Месяц | Организованная деятельность | Задачи организованной деятельности».

Набор видов ОД зависит от возраста группы (Типовая учебная программа ДВО).
ИИ пишет задачи на месяц для каждого вида ОД.
"""
from __future__ import annotations

import json
import re

# key: (ru, kz, en, min_age)
OD = [
    ("phys", "Физическая культура", "Дене шынықтыру", "Physical education", 1),
    ("speech", "Развитие речи", "Сөйлеуді дамыту", "Speech development", 1),
    ("lit", "Художественная литература", "Көркем әдебиет", "Fiction", 1),
    ("literacy", "Основы грамоты", "Сауат ашу негіздері", "Basics of literacy", 4),
    ("lang2", "Казахский язык", "Орыс тілі", "Kazakh language", 3),
    ("sensor", "Сенсорика", "Сенсорика", "Sensory development", 1),
    ("math", "Основы математики", "Математика негіздері", "Basics of mathematics", 3),
    ("construct", "Конструирование", "Құрастыру", "Construction", 2),
    ("world", "Ознакомление с окружающим миром", "Қоршаған ортамен танысу", "Getting to know the world", 1),
    ("draw", "Рисование", "Сурет салу", "Drawing", 1),
    ("model", "Лепка", "Мүсіндеу", "Modelling", 1),
    ("applique", "Аппликация", "Жапсыру", "Applique", 3),
    ("music", "Музыка", "Музыка", "Music", 1),
]

HEADER = {
    "ru": {
        "title": "Перспективный план организованной деятельности на {year} учебный год",
        "sub": "(на основе Типовой учебной программы дошкольного воспитания и обучения)",
        "org": "Организация образования", "group": "Группа", "age": "Возраст детей",
        "period": "На какой период составлен",
        "cols": ["Месяц", "Организованная деятельность", "Задачи организованной деятельности"],
    },
    "kz": {
        "title": "{year} оқу жылына арналған ұйымдастырылған іс-әрекеттің перспективалық жоспары",
        "sub": "(Мектепке дейінгі тәрбие мен оқытудың үлгілік оқу бағдарламасы негізінде)",
        "org": "Білім беру ұйымы", "group": "Топ", "age": "Балалардың жасы",
        "period": "Қандай кезеңге құрылды",
        "cols": ["Ай", "Ұйымдастырылған іс-әрекет", "Ұйымдастырылған іс-әрекеттің міндеттері"],
    },
    "en": {
        "title": "Long-term plan of organized activities for the {year} academic year",
        "sub": "(based on the Standard preschool education curriculum)",
        "org": "Educational organization", "group": "Group", "age": "Children's age",
        "period": "Period covered",
        "cols": ["Month", "Organized activity", "Objectives of the organized activity"],
    },
}

_AGE_WORDS = [
    (r"предшкол|мектепалды|мектепке дейінгі даярлық|pre-?school|5\s*[-–]\s*6", 5),
    (r"старш|ересек|senior|4\s*[-–]\s*5", 4),
    (r"средн|ортаңғы|middle|3\s*[-–]\s*4", 3),
    (r"младш|кіші|junior|2\s*[-–]\s*3", 2),
    (r"ясел|ясли|бөбек|ерте жас|nursery|toddler|1\s*[-–]\s*2", 1),
]


def form_lang(lang: str) -> str:
    return lang if lang in ("kz", "en") else "ru"


def age_from_group(text: str) -> int:
    t = (text or "").lower()
    for pattern, age in _AGE_WORDS:
        if re.search(pattern, t):
            return age
    m = re.search(r"\b([1-6])\b", t)
    return int(m.group(1)) if m else 3


def age_label(age: int, lang: str) -> str:
    fl = form_lang(lang)
    return {"kz": f"{age}-{age + 1} жас", "en": f"{age}-{age + 1} years"}.get(fl, f"{age}-{age + 1} лет")


def od_for_age(age: int, lang: str) -> list[tuple[str, str]]:
    i = {"ru": 1, "kz": 2, "en": 3}[form_lang(lang)]
    return [(row[0], row[i]) for row in OD if age >= row[4]]


def school_year(month_text: str, today=None) -> str:
    """«2026-2027» по месяцу (сентябрь–декабрь → текущий/следующий год)."""
    import datetime as dt
    today = today or dt.date.today()
    m = re.search(r"(20\d\d)", month_text or "")
    year = int(m.group(1)) if m else today.year
    autumn = re.search(r"сент|қыркүй|sep|окт|қазан|oct|нояб|қараша|nov|дек|желтоқ|dec|авг|тамыз|aug", (month_text or "").lower())
    if m:
        start = year if autumn else year - 1
    else:
        start = today.year if today.month >= 8 else today.year - 1
    return f"{start}-{start + 1}"


def build_prompt(answers: dict, lang: str) -> tuple[str, list[tuple[str, str]]]:
    fl = form_lang(lang)
    age = age_from_group(answers.get("age_group", ""))
    ods = od_for_age(age, lang)
    language = {"kz": "казахском", "en": "английском"}.get(fl, "русском")
    od_lines = "\n".join(f'  "{k}": {name}' for k, name in ods)
    from handlers.doc_quality import explain_auto
    events = explain_auto(answers.get("events", ""))
    source = answers.get("source_text", "")
    prompt = (
        "Составь перспективный план организованной деятельности детского сада на один месяц "
        f"по форме приказа МП РК №130 и Типовой учебной программе ДВО. Пиши ТОЛЬКО на {language} языке.\n"
        f"Группа: {answers.get('age_group', '')} (возраст детей {age}-{age + 1} лет)\n"
        f"Месяц: {answers.get('month', '')}\n"
        f"Мероприятия / темы месяца: {events}\n"
        + (f"Сообщение воспитателя (учти тему и пожелания): {source}\n" if source else "") + "\n"
        f"Для каждого вида организованной деятельности напиши задачи на этот месяц:\n{od_lines}\n\n"
        "Требования:\n"
        "- 2–4 задачи на вид деятельности, каждая начинается с глагола (формировать, развивать, учить, закреплять, воспитывать…).\n"
        "- Задачи соответствуют возрасту и Типовой программе, учитывают сезон и темы месяца.\n"
        "- Конкретно: какие умения, понятия, техники (например, счёт до 5, звук [с], рисование гуашью, ходьба на носках).\n"
        "- Ячейка до 450 символов. Без ФИО и дат.\n"
        'Ответь ТОЛЬКО JSON: {"tasks": {"<ключ>": "задачи текстом", ...}}'
    )
    return prompt, ods


def parse_ai(raw: str, ods: list[tuple[str, str]]) -> dict | None:
    start, end = (raw or "").find("{"), (raw or "").rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(raw[start:end + 1])
    except Exception:
        return None
    tasks = data.get("tasks") if isinstance(data, dict) else None
    if not isinstance(tasks, dict):
        return None
    clean = {}
    for key, _name in ods:
        val = tasks.get(key)
        if isinstance(val, list):
            val = " ".join(str(v).strip() for v in val if str(v).strip())
        if not isinstance(val, str) or not val.strip():
            return None
        clean[key] = val.strip()[:700]
    return {"tasks": clean}


def plan_text(plan: dict, ods: list[tuple[str, str]]) -> str:
    return "\n".join(f"{name}: {plan['tasks'].get(key, '')}" for key, name in ods)


FALLBACK = {
    "ru": "Формировать и закреплять умения по теме месяца в соответствии с Типовой учебной программой; развивать интерес и самостоятельность; воспитывать доброжелательность.",
    "kz": "Үлгілік оқу бағдарламасына сәйкес айдың тақырыбы бойынша білік-дағдыларды қалыптастыру және бекіту; қызығушылық пен дербестікті дамыту; мейірімділікке тәрбиелеу.",
    "en": "Develop and consolidate the month's skills according to the Standard curriculum; encourage curiosity and independence; foster kindness.",
}
