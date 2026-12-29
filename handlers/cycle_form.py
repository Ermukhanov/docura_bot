"""Циклограмма воспитательно-образовательного процесса — по форме приказа МП РК №130
(Приложение 2, «Циклограмма воспитательно-образовательного процесса»).

23 строки «Примерного режима дня» × 5 дней (Пн–Пт). Строки бывают двух видов:
  • "day"    — у каждого дня своё содержание (его пишет ИИ по теме недели);
  • "common" — одинаково всю неделю (приём пищи, сон, подготовка к прогулке):
               в документе такие ячейки объединяются на все 5 дней.
"""
from __future__ import annotations

import json
import re
from datetime import date, timedelta

# key, kind, ru, kz
ROWS = [
    ("reception", "day", "Прием детей", "Балаларды қабылдау"),
    ("parents", "day",
     "Беседа с родителями или законными представителями ребенка, консультации",
     "Ата-аналармен немесе баланың басқа заңды өкілдерімен әңгімелесу, кеңес беру"),
    ("activity", "day",
     "Детская деятельность (игровая, познавательная, коммуникативная, творческая, экспериментальная, трудовая, двигательная, изобразительная, самостоятельная и другие)",
     "Балалардың іс-әрекеті (ойын, танымдық, коммуникативтік, шығармашылық, эксперименталдық, еңбек, қимыл, бейнелеу, дербес және басқалар)"),
    ("gym", "common", "Утренняя гимнастика", "Ертеңгілік жаттығу"),
    ("breakfast", "common", "Завтрак", "Таңғы ас"),
    ("od_prep", "common",
     "Подготовка к проведению организованной деятельности (далее – ОД)",
     "Ұйымдастырылған іс-әрекетті өткізуге дайындық (бұдан әрі – ҰІӘ)"),
    ("od", "day", "ОД по расписанию", "Кестеге сәйкес ҰІӘ"),
    ("breakfast2", "common", "2-ой завтрак", "2-ші таңғы ас"),
    ("walk_prep", "common", "Подготовка к прогулке", "Серуенге дайындық"),
    ("walk", "day", "Прогулка", "Серуен"),
    ("walk_back", "common", "Возвращение с прогулки", "Серуеннен оралу"),
    ("lunch", "common", "Обед", "Түскі ас"),
    ("nap", "common", "Дневной сон", "Күндізгі ұйқы"),
    ("wakeup", "common", "Постепенный подъем, оздоровительные процедуры", "Ұйқыдан біртіндеп ояту, сауықтыру шаралары"),
    ("snack", "common", "Полдник", "Бесін ас"),
    ("free_play", "day",
     "Самостоятельная деятельность детей (подвижные, национальные, сюжетно-ролевые, настольно-печатные и другие игры), изодеятельность, рассматривание книг и другие",
     "Балалардың дербес іс-әрекеті (қимылдық, ұлттық, сюжетті-рөлдік, үстел үсті-баспа және басқа ойындар), бейнелеу әрекеті, кітаптар қарау және басқалар"),
    ("individual", "day", "Индивидуальная работа с детьми", "Балалармен жеке жұмыс"),
    ("walk2_prep", "common", "Подготовка к прогулке", "Серуенге дайындық"),
    ("walk2", "day", "Прогулка", "Серуен"),
    ("walk2_back", "common", "Возвращение с прогулки", "Серуеннен оралу"),
    ("dinner", "common", "Ужин", "Кешкі ас"),
    ("free_play2", "common",
     "Самостоятельная деятельность детей (подвижные, национальные, сюжетно-ролевые, настольно-печатные и другие игры), изодеятельность, рассматривание книг и другие",
     "Балалардың дербес іс-әрекеті (қимылдық, ұлттық, сюжетті-рөлдік, үстел үсті-баспа және басқа ойындар), бейнелеу әрекеті, кітаптар қарау және басқалар"),
    ("going_home", "day", "Уход детей домой", "Балалардың үйге қайтуы"),
]

DAY_KEYS = [k for k, kind, *_ in ROWS if kind == "day"]
COMMON_KEYS = [k for k, kind, *_ in ROWS if kind == "common"]

HEADER = {
    "ru": {
        "title": "Циклограмма воспитательно-образовательного процесса",
        "org": "Дошкольная организация",
        "group": "Группа",
        "age": "Возраст детей",
        "period": "На какой период составлена (дни недели, месяц, год)",
        "routine": "Примерный режим дня",
        "days": ["Понедельник", "Вторник", "Среда", "Четверг", "Пятница"],
        "topic": "Тема недели",
    },
    "en": {
        "title": "Weekly cyclogram of the educational process",
        "org": "Preschool organization",
        "group": "Class",
        "age": "Children's age",
        "period": "Dates covered (days, month, year)",
        "routine": "Daily routine",
        "days": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"],
        "topic": "Weekly topic",
    },
    "kz": {
        "title": "Тәрбиелеу-білім беру процесінің циклограммасы",
        "org": "Мектепке дейінгі ұйым",
        "group": "Топ",
        "age": "Балалардың жасы",
        "period": "Қандай кезеңге жасалды (апта күндері, ай, жыл)",
        "routine": "Күн тәртібінің үлгісі",
        "days": ["Дүйсенбі", "Сейсенбі", "Сәрсенбі", "Бейсенбі", "Жұма"],
        "topic": "Апта тақырыбы",
    },
}

EN_LABELS = {
    "reception": "Morning reception of children",
    "parents": "Talks and consultations with parents or legal representatives",
    "activity": "Children's activities (play, cognitive, communicative, creative, experimental, work, motor, art, independent, etc.)",
    "gym": "Morning exercises", "breakfast": "Breakfast",
    "od_prep": "Preparation for organized activities (OA)", "od": "Organized activities (OA) by schedule",
    "breakfast2": "Second breakfast", "walk_prep": "Getting ready for a walk", "walk": "Walk",
    "walk_back": "Return from the walk", "lunch": "Lunch", "nap": "Nap time",
    "wakeup": "Gradual wake-up, health procedures", "snack": "Afternoon snack",
    "free_play": "Independent activities (active, national, role-play, board games), art, looking at books, etc.",
    "individual": "Individual work with children", "walk2_prep": "Getting ready for a walk", "walk2": "Walk",
    "walk2_back": "Return from the walk", "dinner": "Dinner",
    "free_play2": "Independent activities (active, national, role-play, board games), art, looking at books, etc.",
    "going_home": "Children going home",
}

# Типовое содержание «общих» строк — если ИИ не прислал своё.
COMMON_DEFAULT = {
    "ru": {
        "gym": "Комплекс утренней гимнастики на неделю (по плану инструктора по физкультуре).",
        "breakfast": "Мытьё рук, культура поведения за столом, приятного аппетита.",
        "od_prep": "Настрой на занятие: игровой момент, подготовка рабочих мест.",
        "breakfast2": "Сок/фрукты. Культурно-гигиенические навыки.",
        "walk_prep": "Последовательное одевание, помощь друг другу.",
        "walk_back": "Раздевание по порядку, мытьё рук.",
        "lunch": "Культурно-гигиенические навыки, этикет за столом.",
        "nap": "Спокойная музыка, чтение сказки, создание условий для сна.",
        "wakeup": "Гимнастика после сна, закаливающие и дыхательные упражнения, хождение по массажным дорожкам.",
        "snack": "Культура приёма пищи.",
        "walk2_prep": "Последовательное одевание, самостоятельность.",
        "walk2_back": "Раздевание по порядку, мытьё рук.",
        "dinner": "Культурно-гигиенические навыки, этикет за столом.",
        "free_play2": "Игры по выбору детей в центрах активности, рассматривание книг.",
    },
    "en": {
        "gym": "Morning exercise set for the week (per the PE instructor's plan).",
        "breakfast": "Hand washing, table manners.", "od_prep": "Getting ready: a play moment, preparing workplaces.",
        "breakfast2": "Juice/fruit. Hygiene skills.", "walk_prep": "Dressing in order, helping each other.",
        "walk_back": "Undressing in order, hand washing.", "lunch": "Hygiene skills, table manners.",
        "nap": "Calm music, a fairy tale, conditions for sleep.",
        "wakeup": "Exercises after the nap, hardening and breathing exercises, massage paths.",
        "snack": "Eating culture.", "walk2_prep": "Dressing in order, independence.",
        "walk2_back": "Undressing in order, hand washing.", "dinner": "Hygiene skills, table manners.",
        "free_play2": "Games of the children's choice in activity centres, looking at books.",
    },
    "kz": {
        "gym": "Аптаның ертеңгілік жаттығу кешені (дене шынықтыру нұсқаушысының жоспары бойынша).",
        "breakfast": "Қол жуу, үстел басындағы мәдениет, «Ас болсын!».",
        "od_prep": "ҰІӘ-ге көңіл күй қалыптастыру: ойын сәті, жұмыс орнын дайындау.",
        "breakfast2": "Шырын/жеміс. Мәдени-гигиеналық дағдылар.",
        "walk_prep": "Ретімен киіну, бір-біріне көмектесу.",
        "walk_back": "Ретімен шешіну, қол жуу.",
        "lunch": "Мәдени-гигиеналық дағдылар, ас ішу әдебі.",
        "nap": "Баяу музыка, ертегі оқу, ұйқыға жағдай жасау.",
        "wakeup": "Ұйқыдан кейінгі жаттығу, шынықтыру және тыныс алу жаттығулары, массаж жолдарымен жүру.",
        "snack": "Ас ішу мәдениеті.",
        "walk2_prep": "Ретімен киіну, дербестік.",
        "walk2_back": "Ретімен шешіну, қол жуу.",
        "dinner": "Мәдени-гигиеналық дағдылар, ас ішу әдебі.",
        "free_play2": "Белсенділік орталықтарында балалардың таңдауы бойынша ойындар, кітап қарау.",
    },
}


def form_lang(lang: str) -> str:
    """Форма утверждена на русском и казахском; для английского — перевод той же формы."""
    return lang if lang in ("kz", "en") else "ru"


def label(row, lang: str) -> str:
    key, _kind, ru, kz = row
    fl = form_lang(lang)
    return kz if fl == "kz" else EN_LABELS[key] if fl == "en" else ru


def row_labels(lang: str) -> list[str]:
    return [label(r, lang) for r in ROWS]


# Государственные праздники с постоянной датой: (месяц, день) → (рус, каз)
HOLIDAYS = {
    (1, 1): ("Новый год", "Жаңа жыл"), (1, 2): ("Новый год", "Жаңа жыл"), (1, 7): ("Рождество", "Рождество"),
    (3, 8): ("Международный женский день", "Халықаралық әйелдер күні"),
    (3, 21): ("Наурыз", "Наурыз мейрамы"), (3, 22): ("Наурыз", "Наурыз мейрамы"), (3, 23): ("Наурыз", "Наурыз мейрамы"),
    (5, 1): ("День единства народа Казахстана", "Қазақстан халқының бірлігі күні"),
    (5, 7): ("День защитника Отечества", "Отан қорғаушы күні"), (5, 9): ("День Победы", "Жеңіс күні"),
    (7, 6): ("День столицы", "Астана күні"), (3, 15): ("День Конституции", "Конституция күні"),  # с 01.07.2026 — 15 марта
    (10, 25): ("День Республики", "Республика күні"), (12, 16): ("День Независимости", "Тәуелсіздік күні"),
}
MONTHS = [("январ", "қаңтар"), ("феврал", "ақпан"), ("март", "наурыз"), ("апрел", "сәуір"), ("ма[йя]", "мамыр"), ("июн", "маусым"),
          ("июл", "шілде"), ("август", "тамыз"), ("сентябр", "қыркүйек"), ("октябр", "қазан"), ("ноябр", "қараша"), ("декабр", "желтоқсан")]


def age_text(text: str, lang: str) -> str:
    """Возраст из текста на языке документа: «средняя, 3-4 года» → «3–4 жас». Пусто — возраст не назван."""
    text = str(text or "").lower()
    m = re.search(r"(?<!\d)([1-7])\s*(?:[-–—]|до|нан|ден)\s*([1-7])(?!\d)", text)
    if m:
        value, last = f"{m.group(1)}–{m.group(2)}", int(m.group(2))
    else:
        m = re.search(r"(?<!\d)([1-7])\s*(?:жас|лет|год|years?)", text) or re.fullmatch(r"\s*([1-7])\s*", text)
        if not m:
            return ""
        value, last = m.group(1), int(m.group(1))
    unit = {"kz": "жас", "en": "years"}.get(form_lang(lang)) or ("год" if value == "1" else "года" if last < 5 else "лет")
    return f"{value} {unit}"


def period_text(period: str, today: date | None = None) -> str:
    """«келесі апта» / «следующая неделя» → точные даты Пн–Пт. Остальное не меняем."""
    text, today = " ".join(str(period or "").split()), today or date.today()
    low = text.lower()
    if re.search(r"\d", low):
        return text
    monday = today - timedelta(days=today.weekday())
    if re.search(r"келесі|следующ|next", low):
        monday += timedelta(days=7)
    elif not re.search(r"осы|бұл|ағымдағы|эт[аоу]|текущ|this|current|автомат|automatic", low):
        return text
    return f"{monday:%d.%m.%Y}–{monday + timedelta(days=4):%d.%m.%Y}"


def day_off(lang: str) -> str:
    return {"kz": "Мереке күні", "en": "Public holiday"}.get(form_lang(lang), "Праздничный день")


def week_monday(period: str, today: date | None = None) -> date | None:
    """Понедельник недели из текста периода: «28.12.2026–03.01.2027» или «11–15 қаңтар». None — не понял."""
    text, today = (period or "").lower(), today or date.today()
    year = None
    m = re.search(r"\b(\d{1,2})\.(\d{1,2})(?:\.(\d{4}))?", text)
    if m:
        day, month, year = int(m.group(1)), int(m.group(2)), int(m.group(3)) if m.group(3) else None
    else:
        day = month = None
        for i, (ru, kz) in enumerate(MONTHS, 1):
            m = re.search(rf"\b(\d{{1,2}})(?:\s*[-–—]\s*\d{{1,2}})?\s*(?:{ru}|{kz})", text)
            if m:
                day, month = int(m.group(1)), i
                break
        y = re.search(r"\b(20\d{2})\b", text)
        year = int(y.group(1)) if y else None
    if not day:
        return None
    try:
        # Без года берём ближайшую к сегодняшней дате неделю (в декабре «11–15 қаңтар» — это следующий год)
        d = date(year, month, day) if year else min((date(today.year + k, month, day) for k in (-1, 0, 1)), key=lambda x: abs((x - today).days))
    except ValueError:
        return None
    return d - timedelta(days=d.weekday())


def holiday_name(d: date) -> tuple[str, str] | None:
    """Праздник или перенос: праздник в субботу/воскресенье переходит на следующий рабочий день.
    7 января — выходной без переноса. Сверено с календарём Минтруда РК на 2027 год."""
    key = (d.month, d.day)
    if key in HOLIDAYS:
        return HOLIDAYS[key]
    if d.weekday() > 4:
        return None
    back = d - timedelta(days=1)  # идём назад через выходные и праздники
    moved = []
    while back.weekday() > 4 or (back.month, back.day) in HOLIDAYS:
        k = (back.month, back.day)
        if back.weekday() > 4 and k in HOLIDAYS and k != (1, 7):
            moved.append(back)
        back -= timedelta(days=1)
    if moved:
        ru, kz = HOLIDAYS[(moved[-1].month, moved[-1].day)]
        return f"{ru}, перенос с {moved[-1]:%d.%m}", f"{kz}, {moved[-1]:%d.%m} күнінен ауыстырылды"
    return None


def week_holidays(period: str, lang: str, today: date | None = None) -> dict[int, str]:
    """{номер дня 0–4: текст} для государственных праздников этой недели."""
    monday = week_monday(period, today)
    if not monday:
        return {}
    out = {}
    for i in range(5):
        d = monday + timedelta(days=i)
        if holiday_name(d):
            ru, kz = holiday_name(d)
            out[i] = (f"Мереке күні, демалыс: {kz} ({d:%d.%m})" if form_lang(lang) == "kz"
                      else f"Public holiday ({d:%d.%m})" if form_lang(lang) == "en" else f"Праздничный выходной: {ru} ({d:%d.%m})")
    return out


GROUPS = [(r"ерте\s+жас|ранн", "Ерте жас тобы", "Группа раннего возраста"), (r"кіші|младш", "Кіші топ", "Младшая группа"),
          (r"ортаң|средн", "Ортаңғы топ", "Средняя группа"), (r"ересек|старш", "Ересек топ", "Старшая группа"),
          (r"мектеп\s*алды|предшкол", "Мектепалды топ", "Предшкольная группа")]


def clean_group(group: str, lang: str) -> str:
    """«Ортаңғы чат» (ошибка диктовки) → «Ортаңғы топ». Названия, номера и возраст не трогаем."""
    text = " ".join(str(group or "").split())
    if not text or form_lang(lang) == "en" or re.search(r"[\d«»\"№(]", text) or len(text.split()) > 3:
        return text
    hits = [(kz, ru) for rx, kz, ru in GROUPS if re.search(rx, text.lower())]
    return hits[0][0 if form_lang(lang) == "kz" else 1] if len(hits) == 1 else text


# Русские слова и частые ошибки, которые ИИ оставляет в казахском документе
KZ_FIXES = [(r"\bЛепка\b", "Мүсіндеу"), (r"\bлепка\b", "мүсіндеу"), (r"\bстихі\b", "өлеңі"), (r"\bстих\b", "өлең"), (r"\bстихотворение\b", "өлең"),
            (r"\bРисование\b", "Сурет салу"), (r"\bКонструирование\b", "Құрастыру"), (r"\bФизкультура\b", "Дене шынықтыру"),
            (r"безенді»", "безендір»"), (r"\bкарточкасы\b", "құттықтау қағазы"), (r"\bкарточкаларын\b", "құттықтау қағаздарын")]


def polish(plan: dict | None, period: str, lang: str) -> dict | None:
    """Чистит язык и ставит праздничные дни вместо занятий."""
    if not plan:
        return plan
    free = week_holidays(period, lang)
    names = {row[0]: label(row, lang).split(" (")[0].strip() for row in ROWS}
    for key, cells in plan["days"].items():
        # «Балаларды қабылдау. …» в каждой ячейке строки «Балаларды қабылдау» — лишний повтор
        name = names.get(key, "")
        cells = [re.sub(rf"^{re.escape(name)}\s*[.:—-]\s*", "", c, flags=re.I) or c if name else c for c in cells]
        if form_lang(lang) == "kz":
            for rx, good in KZ_FIXES:
                cells = [re.sub(rx, good, c) for c in cells]
            from handlers.doc_quality import fix_words
            cells = [fix_words(c, "kz") for c in cells]
        plan["days"][key] = [free.get(i, c) for i, c in enumerate(cells)]
    return plan


OD_KINDS = {
    "kz": "Сөйлеуді дамыту, Көркем әдебиет, Қазақ тілі, Математика негіздері, Қоршаған ортамен таныстыру, Сурет салу, Мүсіндеу, Жапсыру, Құрастыру, Музыка, Дене шынықтыру",
}


def build_prompt(answers: dict, group: str, lang: str) -> str:
    lang = form_lang(lang)
    language = {"kz": "казахском", "en": "английском"}.get(lang, "русском")
    day_rows = "\n".join(f'  "{r[0]}": {label(r, lang)}' for r in ROWS if r[1] == "day")
    od_word = {"kz": "ҰІӘ", "en": "OA"}.get(lang, "ОД")
    from handlers.doc_quality import explain_auto
    source = answers.get("source_text", "")
    return (
        f"Составь циклограмму воспитательно-образовательного процесса детского сада на неделю "
        f"по форме приказа МП РК №130. Пиши ТОЛЬКО на {language} языке.\n"
        f"Тема недели: {answers.get('week_topic', '')}\nГруппа/возраст: {group}\n"
        f"Период: {answers.get('period', '')}\nМероприятия недели (если есть): {explain_auto(answers.get('events', ''))}\n"
        + (f"Сообщение воспитателя (учти пожелания): {source}\n" if source else "") + "\n"
        f"Заполни строки, у которых каждый день своё содержание (ключ: название строки):\n{day_rows}\n\n"
        "Требования:\n"
        f"- «{od_word} по расписанию»: 2 вида деятельности в день (названия бери отсюда: " + OD_KINDS.get(lang, "развитие речи, основы математики, "
        "ознакомление с окружающим, худ. литература, рисование, лепка, аппликация, конструирование, музыка, "
        "физическая культура, казахский язык") + "), у каждого — тема и одна задача, связанные с темой недели.\n"
        "- Приём детей, беседа с родителями, детская деятельность, прогулка (с наблюдением, трудом и подвижной игрой), "
        "самостоятельная деятельность, индивидуальная работа (навык и с кем: «с подгруппой детей»), уход домой — "
        "конкретно и по теме недели, без выдуманных ФИО.\n"
        "- Дни не повторяют друг друга; реальные игры, стихи, песни; подходит возрасту группы.\n"
        "- Каждая ячейка: 1–3 коротких предложения, до 230 символов.\n"
        "- Мероприятия недели учитывай только если они указаны выше.\n"
        "- Не повторяй в ячейке название строки. Занятия и прогулки безопасны для возраста детей.\n"
        "- Воспитатель мог ошибиться при вводе: исправь опечатки в теме, не копируй их.\n"
        + ("- Казахский язык чистый и грамотный: без русских слов (не «лепка», «стих», «карточка»), короткие естественные фразы.\n" if lang == "kz" else "") +
        f'Также дай название комплекса утренней гимнастики на неделю в поле "gym".\n'
        'Ответь ТОЛЬКО JSON: {"days": {"reception": [5 строк], ..., "going_home": [5 строк]}, "gym": "..."}'
    )


def parse_ai(raw: str) -> dict | None:
    """Разбирает ответ ИИ. Возвращает {"days": {key: [5]}, "gym": str} или None."""
    start, end = (raw or "").find("{"), (raw or "").rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(raw[start:end + 1])
    except Exception:
        return None
    days = data.get("days") if isinstance(data, dict) else None
    if not isinstance(days, dict):
        return None
    clean = {}
    for key in DAY_KEYS:
        cells = days.get(key)
        if not (isinstance(cells, list) and len(cells) == 5 and all(isinstance(c, str) and c.strip() for c in cells)):
            return None
        clean[key] = [c.strip()[:400] for c in cells]
    gym = data.get("gym") if isinstance(data.get("gym"), str) else ""
    return {"days": clean, "gym": gym.strip()[:200]}


def plan_text(plan: dict, lang: str) -> str:
    """Текстовая версия — для истории документов."""
    fl = form_lang(lang)
    days = HEADER[fl]["days"]
    lines = []
    for row in ROWS:
        key, kind = row[0], row[1]
        name = label(row, lang)
        if kind == "day":
            lines.append(name)
            lines += [f"  {d}: {c}" for d, c in zip(days, plan["days"][key])]
        elif key == "gym" and plan.get("gym"):
            lines.append(f"{name}: {plan['gym']}")
    return "\n".join(lines)


def common_text(key: str, plan: dict | None, lang: str) -> str:
    fl = form_lang(lang)
    if key == "gym" and plan and plan.get("gym"):
        return plan["gym"]
    return COMMON_DEFAULT[fl][key]
