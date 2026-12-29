"""
Docura.kz — профессиональный Word генератор
Стандарт: Times New Roman 14pt, поля ГОСТ, кириллица
"""
import os
import re
import tempfile
from datetime import datetime
from handlers.doc_schemas import label as _label, DAYS as _DAYS, L as _L
from docx import Document
from docx.shared import Pt, Cm, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_ALIGN_VERTICAL
from docx.enum.section import WD_ORIENT
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

# ── Цвета ─────────────────────────────────────────────
NAVY  = RGBColor(0x1A, 0x2E, 0x5A)
BLUE  = RGBColor(0x2E, 0x75, 0xB6)
GRAY  = RGBColor(0x59, 0x59, 0x59)
BLACK = RGBColor(0x1A, 0x20, 0x2C)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
LIGHT_BLUE_HEX = "EBF3FB"
NAVY_HEX       = "1A2E5A"
BLUE_HEX       = "2E75B6"

FONT_MAIN = "Times New Roman"
FONT_SIZE_MAIN = 14  # ГОСТ РК для официальных документов


def _set_cell_color(cell, hex_color: str):
    tc   = cell._tc
    tcPr = tc.get_or_add_tcPr()
    for old in tcPr.findall(qn("w:shd")):
        tcPr.remove(old)
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"),   "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"),  hex_color)
    tcPr.append(shd)


def _set_cell_borders(cell, color_hex="C8D8E8", size="4"):
    tc   = cell._tc
    tcPr = tc.get_or_add_tcPr()
    borders = OxmlElement("w:tcBorders")
    for side in ("top", "bottom", "left", "right"):
        el = OxmlElement(f"w:{side}")
        el.set(qn("w:val"),   "single")
        el.set(qn("w:sz"),    size)
        el.set(qn("w:space"), "0")
        el.set(qn("w:color"), color_hex)
        borders.append(el)
    tcPr.append(borders)


def _add_paragraph_border_left(para, color_hex=BLUE_HEX, size="18"):
    """Синяя полоска слева у параграфа"""
    pPr  = para._p.get_or_add_pPr()
    pBdr = OxmlElement("w:pBdr")
    left = OxmlElement("w:left")
    left.set(qn("w:val"),   "single")
    left.set(qn("w:sz"),    size)
    left.set(qn("w:space"), "8")
    left.set(qn("w:color"), color_hex)
    pBdr.append(left)
    pPr.append(pBdr)


def _add_hrule(doc, color_hex=BLUE_HEX, size="12"):
    """Горизонтальная линия"""
    p   = doc.add_paragraph()
    pPr = p._p.get_or_add_pPr()
    pBdr = OxmlElement("w:pBdr")
    bot = OxmlElement("w:bottom")
    bot.set(qn("w:val"),   "single")
    bot.set(qn("w:sz"),    size)
    bot.set(qn("w:space"), "1")
    bot.set(qn("w:color"), color_hex)
    pBdr.append(bot)
    pPr.append(pBdr)
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after  = Pt(0)
    return p


def _run(para, text, bold=False, italic=False, size=None, color=None, font=None):
    run = para.add_run(text)
    run.font.name  = font or FONT_MAIN
    run.font.size  = Pt(size or FONT_SIZE_MAIN)
    run.font.bold  = bold
    run.font.italic = italic
    if color:
        run.font.color.rgb = color
    return run


def _para(doc, text="", align=WD_ALIGN_PARAGRAPH.LEFT,
          bold=False, italic=False, size=None, color=None,
          space_before=0, space_after=4, first_indent=None,
          keep_with_next=False):
    p = doc.add_paragraph()
    p.alignment = align
    p.paragraph_format.space_before    = Pt(space_before)
    p.paragraph_format.space_after     = Pt(space_after)
    p.paragraph_format.keep_with_next  = keep_with_next
    if first_indent is not None:
        p.paragraph_format.first_line_indent = Cm(first_indent)
    if text:
        _run(p, text, bold=bold, italic=italic, size=size, color=color)
    return p


def _add_application(doc, content: str, title: str):
    """Заявление и объяснительная: кому/от кого — справа вверху, заголовок по центру, текст."""
    from handlers.doc_quality import split_application
    from handlers.rag_base import is_ai_disclaimer
    top, head, body = split_application(content, title)
    for line in top:
        p = _para(doc, line, space_after=0)
        p.paragraph_format.left_indent = Cm(8.5)
    _para(doc, head, align=WD_ALIGN_PARAGRAPH.CENTER, bold=True, size=14, space_before=24, space_after=12)
    for line in body:
        if not is_ai_disclaimer(line):
            _para(doc, line, align=WD_ALIGN_PARAGRAPH.JUSTIFY, first_indent=1.25, space_after=3)


def _add_signature_block(doc, teacher_name: str, director_name: str, lang: str = "ru", doc_type: str = ""):
    """Добавляет обязательный блок подписей в конец каждого Word-документа —
    на языке ВЫБРАННОГО документа, а не жёстко на русском. Раньше этот блок
    был захардкожен по-русски и generate_word() даже не принимала параметр
    языка — казахский/английский документ получал русскую подпись в конце."""
    labels = {
        "ru": {"staff": "Педагог", "head": "Руководитель", "date": "Дата", "seal": "М.П."},
        "kz": {"staff": "Педагог", "head": "Басшы", "date": "Күні", "seal": "М.О."},
        "en": {"staff": "Staff member", "head": "Head", "date": "Date", "seal": "Seal"},
    }.get(lang, {"staff": "Педагог", "head": "Руководитель", "date": "Дата", "seal": "М.П."})
    from handlers.doc_quality import APPLICATIONS, STAFF_ONLY, OWN_SIGNATURES, WITH_SEAL
    from handlers.rag_base import AI_DISCLAIMER
    teacher_name = _clean(teacher_name)
    director_name = _clean(director_name)
    note = AI_DISCLAIMER.get(lang, AI_DISCLAIMER["ru"])
    doc.add_paragraph().paragraph_format.space_before = Pt(12)
    if doc_type in APPLICATIONS:
        sign = {"kz": "Қолы", "en": "Signature"}.get(lang, "Подпись")
        _para(doc, f"{labels['date']}: ____________________        {sign}: ____________________" + (f"  {teacher_name}" if teacher_name else ""), space_before=12)
        return  # личное заявление: ни руководителя, ни печати, ни отметки о проверке
    if doc_type in OWN_SIGNATURES:  # подписи комиссии/председателя — в самом тексте
        _para(doc, note, italic=True, size=9, space_before=8)
        return
    _add_hrule(doc, "A0AEC0", "6")
    if doc_type in STAFF_ONLY:
        _para(doc, f"{labels['staff']}: {teacher_name or '____________________'}" + ("  ____________" if teacher_name else ""), space_before=6)
        _para(doc, f"{labels['date']}: ____________________")
        _para(doc, note, italic=True, size=9, space_before=8)
        return
    _para(doc, f"{labels['staff']}: {teacher_name or '____________________'}" + ("  ____________" if teacher_name else ""), space_before=6)
    _para(doc, f"{labels['head']}: {director_name or '____________________'}" + ("  ____________" if director_name else ""))
    _para(doc, f"{labels['date']}: ____________________")
    if not doc_type or doc_type in WITH_SEAL:
        _para(doc, labels["seal"])
    _para(doc, note, italic=True, size=9, space_before=8)


def _strip_none_values(content: str, keep_signatures: bool = False) -> str:
    """Страховка: «Класс: None» / «ФИО: null» от модели превращаем в поле для заполнения от руки."""
    import re as _re
    content = content or ""
    # Markdown-разметка модели не должна попадать в Word как символы: «## 1. Причина», «**жирный**».
    content = _re.sub(r"(?m)^\s*#{1,6}\s+", "", content)
    content = _re.sub(r"\*\*(.+?)\*\*", r"\1", content)
    content = _re.sub(r"(?im)^(\s*[^:\n]{1,60}:\s*)(?:None|null|nan)\s*$", r"\1____________________", content)
    # Генератор сам ставит блок подписей в конце. Если модель тоже написала
    # «Учитель: ____ / Директор: ____ / Дата / М.П.» — в документе было две подписи.
    sig = _re.compile(r"^\s*(?:(?:балабақша|мектеп|топ|аға|старш\w+|детск\w+ сад\w*)\s+)?(аты-жөні|фио|учитель|классный руководитель|кл\.\s*рук\w*|директор|педагог|воспитатель|руководитель|заведующ\w*|"
                      r"подпись|дата|м\.\s*п\.?|мұғалім|(?:сынып |топ )?жетекші\w*|басшы|меңгеруші\w*|тәрбиеші\w*|күні|қолы|м\.\s*о\.?|"
                      r"teacher|director|head|signature|date|seal)\b[^\n]*$", _re.I)
    # Отметка об ИИ стоит последней строкой: из-за неё подписи над ней не распознавались
    from handlers.rag_base import is_ai_disclaimer
    content = "\n".join(l for l in content.split("\n") if not is_ai_disclaimer(l))
    if keep_signatures:
        return content
    lines = content.rstrip().split("\n")
    cut = len(lines)
    for k in range(len(lines) - 1, max(-1, len(lines) - 12), -1):
        ln = lines[k].strip()
        if not ln:
            continue
        if sig.match(ln) and ("_" in ln or len(" ".join(ln.split())) < 40):
            cut = k
            continue
        break
    if cut < len(lines) and any("_" in l or re.search(r":\s*/?\s*/?\s*$", l) for l in lines[cut:]):
        content = "\n".join(lines[:cut]).rstrip()
    return content


def _clean(value) -> str:
    """None, «None», «null» и пустые строки — это отсутствие данных, а не текст для документа."""
    text = "" if value is None else str(value).strip()
    return "" if text.lower() in {"none", "null", "nan", "-", "—"} else text

def validate_cycle_schedule_data(data: dict) -> list[str]:
    """Проверяет обязательные поля до создания циклограммы."""
    labels = {
        "group": "группа",
        "period": "неделя или даты",
        "week_topic": "тема недели",
    }
    return [label for key, label in labels.items() if not str(data.get(key, "")).strip()]


def generate_word(content: str, title: str, teacher_name: str = "", director_name: str = "", cycle_data: dict | None = None, monitoring_data: dict | None = None, registry_doc_type: str = "", lang: str = "ru", perspective_data: dict | None = None) -> str:
    """
    Генерирует красивый Word документ по стандартам РК.
    Возвращает путь к .docx файлу.
    lang — язык ВЫБРАННОГО документа (doc_lang), влияет на подписи блока в конце
    (см. _add_signature_block). Основной текст документа уже приходит на нужном
    языке от Claude — здесь локализуются только элементы, которые генератор
    добавляет сам (не через LLM): подписи, шапки таблиц циклограммы/мониторинга.
    """
    doc = Document()
    doc.core_properties.author = "Docura"

    is_dev_card = (
        registry_doc_type in ("kg_individual_development_card", "development_monitoring", "kg_monitoring")
        or bool(monitoring_data)
    )

    # ── Страница: поля ГОСТ РК ────────────────────────
    for section in doc.sections:
        if is_dev_card:
            section.orientation   = WD_ORIENT.LANDSCAPE
            section.page_width    = Cm(29.7)
            section.page_height   = Cm(21.0)
            section.left_margin   = Cm(2.0)
            section.right_margin  = Cm(2.0)
            section.top_margin    = Cm(1.0)
            section.bottom_margin = Cm(1.5)
        elif cycle_data or perspective_data:
            # Таблица 6 столбцов × 23 строки: узкие поля, чтобы текст помещался
            section.left_margin   = Cm(1.5)
            section.right_margin  = Cm(1.0)
            section.top_margin    = Cm(1.2)
            section.bottom_margin = Cm(1.2)
            section.orientation   = WD_ORIENT.LANDSCAPE
            section.page_width    = Cm(29.7)
            section.page_height   = Cm(21.0)
        else:
            section.left_margin   = Cm(3.0)   # 30мм
            section.right_margin  = Cm(1.5)   # 15мм
            section.top_margin    = Cm(2.0)   # 20мм
            section.bottom_margin = Cm(2.0)   # 20мм
            section.page_width    = Cm(21.0)  # A4
            section.page_height   = Cm(29.7)

    # ── Стиль Normal по умолчанию ─────────────────────
    style = doc.styles["Normal"]
    style.font.name = FONT_MAIN
    style.font.size = Pt(12 if is_dev_card else FONT_SIZE_MAIN)
    style.paragraph_format.line_spacing = Pt(14 if is_dev_card else 18)
    style.paragraph_format.space_after  = Pt(0)

    # Бренд Docura сохраняется только в метаданных файла.

    from handlers.doc_quality import APPLICATIONS, OWN_SIGNATURES
    is_application = registry_doc_type in APPLICATIONS
    if not is_dev_card and not cycle_data and not perspective_data and not is_application:  # у официальных форм свой заголовок
        # ── ЗАГОЛОВОК ДОКУМЕНТА ───────────────────────────
        _para(doc, title.upper(),
              align=WD_ALIGN_PARAGRAPH.CENTER,
              bold=True, size=16, color=NAVY,
              space_before=6, space_after=6)

        # Синяя линия под заголовком
        _add_hrule(doc, BLUE_HEX, "12")
        doc.add_paragraph().paragraph_format.space_after = Pt(6)

    # ── ПАРСИМ СОДЕРЖИМОЕ ─────────────────────────────
    if is_dev_card:
        _add_development_monitoring(doc, monitoring_data or {})
    elif cycle_data:
        _add_kindergarten_cycle_schedule(doc, cycle_data)
    elif perspective_data:
        _add_perspective_plan(doc, perspective_data)
    elif is_application:
        _add_application(doc, _strip_none_values(content), title)
    else:
        clean = _strip_none_values(_strip_repeated_title(content, title), registry_doc_type in OWN_SIGNATURES)
        for _ in range(3):  # название могло повториться двумя-тремя строками подряд
            again = _strip_repeated_title(clean, title)
            if again == clean:
                break
            clean = again
        _parse_content(doc, re.sub(r"\n\s*\n(\s*\n)+", "\n\n", clean).strip("\n"))

    _add_signature_block(doc, teacher_name, director_name, lang, registry_doc_type)

    fname = os.path.join(tempfile.gettempdir(), f"docura_{datetime.now().strftime('%Y%m%d_%H%M%S')}.docx")
    doc.save(fname)
    return fname


def _letters(s: str) -> str:
    return re.sub(r"[^0-9a-zа-яёәғқңөұүһі]", "", (s or "").lower())


def _strip_repeated_title(content: str, title: str) -> str:
    """Генератор сам печатает заголовок документа. Если модель начала текст с того же
    заголовка, первая строка дублировала его в Word — убираем её."""
    lines = (content or "").split("\n")
    want = _letters(title)
    for idx, line in enumerate(lines):
        if not line.strip():
            continue
        got = _letters(line)
        # «КРАТКОСРОЧНЫЙ ПЛАН (КСП)» и «КРАТКОСРОЧНЫЙ ПЛАН УРОКА» — тоже повтор: строка-заголовок
        # капсом, совпадающая с названием по первым двум словам.
        tw = re.findall(r"\w+", title.lower())[:2]
        lw = re.findall(r"\w+", line.lower())[:2]
        same_head = len(tw) == 2 and tw == lw and line.strip().upper() == line.strip() and len(line.strip()) < 70
        # «ХАТ» под «АТА-АНАЛАРҒА ХАТ», «СПРАВКА» под «СПРАВКА ОБ ОТСУТСТВИИ»: все слова строки уже есть в названии
        words = re.findall(r"\w+", line.lower())
        inside = (line.strip().upper() == line.strip() and 0 < len(words) <= 4
                  and all(any(t[:5] == w[:5] for t in re.findall(r"\w+", title.lower())) for w in words))
        # «ТӘРБИЕШІНІҢ АЙЛЫҚ ЕСЕБІ» под «ТӘРБИЕШІ ЕСЕБІ»; «обследования … условий» под «АКТ ОБСЛЕДОВАНИЯ … УСЛОВИЙ»
        stems = [t[:5] for t in re.findall(r"\w+", title.lower())]
        hit = sum(w[:5] in stems for w in words)
        near = (0 < len(words) <= 7 and hit >= 2 and hit / len(words) > 0.6 and ":" not in line and "|" not in line
                and not line.strip().endswith("."))
        same_head = same_head or inside or near
        if want and got and (same_head or got == want or (len(got) > 6 and (got in want or want in got))):
            return "\n".join(lines[:idx] + lines[idx + 1:])
        break
    return content


def _add_individual_development_card(doc, data: dict):
    """Формирует индивидуальную карту развития ребёнка по единому эталону Жеке даму картасы."""
    _add_development_monitoring(doc, data)



def _cycle_fallback_plan(topic: str, lang: str) -> dict:
    """Запасной план, если ИИ недоступен: по форме, с темой недели в каждом дне."""
    from handlers.cycle_form import form_lang
    fl = form_lang(lang)
    t = topic
    if fl == "en":
        days = {k: [f"{name} — topic «{t}», day {d + 1}." for d in range(5)] for k, name in (
            ("reception", "Greeting, talk"), ("parents", "Talk with parents"), ("activity", "Didactic and role-play games"),
            ("od", "Organized activities"), ("walk", "Observation and outdoor games"), ("free_play", "Free play"),
            ("individual", "Individual work (small group)"), ("walk2", "Evening walk, games"), ("going_home", "Talk with parents about the day"))}
    elif fl == "kz":
        days = {
            "reception": [f"Балаларды жылы қабылдау. «{t}» тақырыбы бойынша әңгіме.", f"«{t}» суреттерін қарау, сұрақ-жауап.", f"Таңғы шеңбер: «{t}» туралы не білеміз?", f"«{t}» бойынша саусақ ойыны.", f"Апта бойы «{t}» туралы білгенімізді еске түсіру."],
            "parents": ["Балалардың көңіл күйі туралы әңгіме.", f"«{t}» тақырыбы бойынша кеңес.", "Балалардың денсаулығы туралы жеке әңгіме.", "Үйде оқуға арналған тақпақ ұсыну.", "Апта қорытындысы бойынша ата-аналармен әңгіме."],
            "activity": [f"«{t}» бойынша дидактикалық ойын.", "Сюжетті-рөлдік ойын.", "Бейнелеу әрекеті: еркін сурет салу.", "Құрастыру ойыны.", "Эксперименттік әрекет."],
            "od": [f"Сөйлеуді дамыту: «{t}». Қазақ тілі.", f"Математика негіздері: «{t}» бойынша санау. Музыка.", f"Қоршаған ортамен танысу: «{t}». Сурет салу.", f"Көркем әдебиет: «{t}» туралы тақпақ. Дене шынықтыру.", f"Құрастыру: «{t}». Мүсіндеу."],
            "walk": ["Ауа райын бақылау; «Ақ серек, көк серек» ойыны.", "Ағаштарды бақылау; еңбек: ауланы тазалау.", "Құстарды бақылау; «Мысық пен тышқан» ойыны.", "Аспанды бақылау; «Тымпи-тымпи» ұлттық ойыны.", "Қарды бақылау; еркін қимыл ойындары."],
            "free_play": ["Үстел үсті ойындары.", "Ұлттық ойындар: асық.", "Кітап бұрышында кітап қарау.", "Сюжетті-рөлдік ойын «Отбасы».", "Таңдау бойынша еркін ойындар."],
            "individual": ["Сөйлеуді дамыту бойынша жеке жұмыс.", "Санауды бекіту (кіші топпен).", "Қаламды дұрыс ұстау.", "Тақпақ жаттау.", "Түстерді ажырату."],
            "walk2": ["Кешкі бақылау; қимылды ойын.", "Еркін ойындар.", "Ұлттық ойын.", "Қимылды ойын «Қуып жет».", "Балалардың таңдауы бойынша ойындар."],
            "going_home": ["Ата-аналармен күн қорытындысы туралы әңгіме.", "Үйге тапсырма: суреттер қарау.", "Ата-аналарға кеңес.", "Балалардың жетістіктері туралы әңгіме.", "Демалыс күндеріне тілек."],
        }
    else:
        days = {
            "reception": [f"Тёплый приём детей. Беседа по теме «{t}».", f"Рассматривание иллюстраций по теме «{t}».", f"Утренний круг: что мы знаем о теме «{t}»?", f"Пальчиковая игра по теме «{t}».", f"Вспоминаем, что узнали за неделю о теме «{t}»."],
            "parents": ["Беседа о самочувствии детей.", f"Консультация по теме «{t}».", "Индивидуальная беседа о здоровье ребёнка.", "Рекомендация стихотворения для чтения дома.", "Беседа с родителями об итогах недели."],
            "activity": [f"Дидактическая игра по теме «{t}».", "Сюжетно-ролевая игра.", "Изодеятельность: свободное рисование.", "Конструктивная игра.", "Экспериментальная деятельность."],
            "od": [f"Развитие речи: «{t}». Казахский язык.", f"Основы математики: счёт по теме «{t}». Музыка.", f"Ознакомление с окружающим: «{t}». Рисование.", f"Художественная литература: стихи о теме «{t}». Физическая культура.", f"Конструирование: «{t}». Лепка."],
            "walk": ["Наблюдение за погодой; подвижная игра «Ақ серек, көк серек».", "Наблюдение за деревьями; труд: уборка участка.", "Наблюдение за птицами; игра «Кошки-мышки».", "Наблюдение за небом; национальная игра «Тымпи-тымпи».", "Наблюдение за снегом; свободная двигательная активность."],
            "free_play": ["Настольно-печатные игры.", "Национальные игры: асыки.", "Рассматривание книг в книжном уголке.", "Сюжетно-ролевая игра «Семья».", "Свободные игры по выбору детей."],
            "individual": ["Индивидуальная работа по развитию речи.", "Закрепление счёта (с подгруппой детей).", "Правильный захват карандаша.", "Заучивание стихотворения.", "Различение цветов."],
            "walk2": ["Вечернее наблюдение; подвижная игра.", "Свободные игры.", "Национальная игра.", "Подвижная игра «Догони».", "Игры по выбору детей."],
            "going_home": ["Беседа с родителями об итогах дня.", "Задание домой: рассмотреть иллюстрации.", "Советы родителям.", "Беседа о достижениях детей.", "Пожелания на выходные."],
        }
    return {"days": days, "gym": ""}


def _add_kindergarten_cycle_schedule(doc, data: dict):
    """Циклограмма по форме приказа МП РК №130 (Приложение 2): 23 строки режима дня × Пн–Пт."""
    from handlers.cycle_form import ROWS, HEADER, form_lang, common_text, clean_group, age_text, period_text, week_holidays, day_off, label as row_label
    missing = validate_cycle_schedule_data(data)
    if missing:
        raise ValueError("Не заполнены обязательные поля: " + ", ".join(missing))

    def value(key):
        return _clean(data.get(key)) or "________________"

    lang = data.get("lang", "ru")
    fl = form_lang(lang)
    H = HEADER[fl]
    topic = value("week_topic")
    group = clean_group(value("group"), lang)
    age_src = group
    # Возраст стоит отдельной строкой — в названии группы его не повторяем
    short = re.sub(r"[\s,(]*\d\s*[-–—]\s*\d\s*(?:жас\w*|лет|года?|years?)?\)?\s*$", "", group, flags=re.I).strip(" ,")
    if short and short != group:
        group = clean_group(short, lang)
    group = group[:1].upper() + group[1:]
    period = period_text(value("period"))
    free = week_holidays(period, lang)  # праздничные дни недели: занятий и режима в них нет
    age = age_text(data.get("age"), lang) or age_text(age_src, lang) or "________________"

    _para(doc, H["title"].upper(), align=WD_ALIGN_PARAGRAPH.CENTER, bold=True, size=13, color=NAVY, space_after=6)
    for label, text in [(H["org"], value("organization")), (H["group"], group), (H["age"], age),
                        (H["period"], period), (H["topic"], topic)]:
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(0)
        _run(p, label + ": ", bold=True, size=10, color=NAVY)
        _run(p, text, size=10)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)

    plan = data.get("grid") if isinstance(data.get("grid"), dict) else None
    if not plan:
        plan = _cycle_fallback_plan(topic, lang)
    events = str(data.get("events", "")).strip()
    add_events = (not data.get("grid")) and events and events.lower() not in {"нет", "жоқ", "none", "no"}

    table = doc.add_table(rows=1 + len(ROWS), cols=6)
    table.style = "Table Grid"
    table.autofit = False
    widths = [Cm(4.2)] + [Cm(4.6)] * 5
    for row in table.rows:
        # Строку не разрывать между страницами
        cant = OxmlElement("w:cantSplit")
        cant.set(qn("w:val"), "true")
        row._tr.get_or_add_trPr().append(cant)
        for cell, w in zip(row.cells, widths):
            cell.width = w
    for c_idx, header in enumerate([H["routine"], *H["days"]]):
        cell = table.rows[0].cells[c_idx]
        _set_cell_color(cell, NAVY_HEX)
        _set_cell_borders(cell, NAVY_HEX)
        p = cell.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        _run(p, header, bold=True, size=9, color=WHITE)
    # Шапка повторяется на каждой странице
    trPr = table.rows[0]._tr.get_or_add_trPr()
    hdr = OxmlElement("w:tblHeader")
    hdr.set(qn("w:val"), "true")
    trPr.append(hdr)

    for r_idx, form_row in enumerate(ROWS, start=1):
        key, kind = form_row[0], form_row[1]
        row = table.rows[r_idx]
        label_cell = row.cells[0]
        _set_cell_color(label_cell, LIGHT_BLUE_HEX)
        _set_cell_borders(label_cell)
        _run(label_cell.paragraphs[0], row_label(form_row, lang), bold=True, size=8, color=NAVY)
        if kind == "common":
            # Общий текст — на все рабочие дни; праздничный день из объединения исключаем
            d = 0
            while d < 5:
                end = d
                while d not in free and end + 1 < 5 and end + 1 not in free:
                    end += 1
                cell = row.cells[d + 1].merge(row.cells[end + 1]) if end > d else row.cells[d + 1]
                _set_cell_borders(cell)
                p = cell.paragraphs[0]
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                _run(p, day_off(lang) if d in free else common_text(key, plan, lang), size=8)
                d = end + 1
            continue
        cells = plan["days"].get(key) or [""] * 5
        for d in range(5):
            cell = row.cells[d + 1]
            _set_cell_borders(cell)
            text = cells[d]
            if d in free:
                _run(cell.paragraphs[0], free[d] if r_idx == 1 else day_off(lang), size=8)
                continue
            if add_events and key == "od":
                text += " " + _L("Учесть при планировании", "Жоспарлау кезінде ескеру", "To consider when planning")[lang if lang in ("ru", "kz", "en") else "ru"] + f": {events}."
            _run(cell.paragraphs[0], text, size=8)

    # Плотный межстрочный интервал внутри таблицы (у стиля Normal он 18 pt)
    for row in table.rows:
        for cell in row.cells:
            for p in cell.paragraphs:
                p.paragraph_format.line_spacing = 1.0
                p.paragraph_format.space_after = Pt(0)
                p.paragraph_format.space_before = Pt(0)



def _add_perspective_plan(doc, data: dict):
    """Перспективный план по форме приказа МП РК №130: Месяц | ОД | Задачи."""
    from handlers import perspective_form as pf
    lang = data.get("lang", "ru")
    fl = pf.form_lang(lang)
    H = pf.HEADER[fl]
    group = _clean(data.get("age_group")) or "________________"
    month = _clean(data.get("month")) or "________________"
    age = pf.age_from_group(group)
    ods = pf.od_for_age(age, lang)
    plan = data.get("plan") if isinstance(data.get("plan"), dict) else {"tasks": {}}

    _para(doc, H["title"].format(year=pf.school_year(month)).upper(), align=WD_ALIGN_PARAGRAPH.CENTER, bold=True, size=13, color=NAVY, space_after=0)
    _para(doc, H["sub"], align=WD_ALIGN_PARAGRAPH.CENTER, italic=True, size=10, space_after=6)
    for label, text in [(H["org"], _clean(data.get("organization")) or "________________"), (H["group"], group),
                        (H["age"], pf.age_label(age, lang)), (H["period"], month)]:
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(0)
        _run(p, label + ": ", bold=True, size=10, color=NAVY)
        _run(p, text, size=10)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)

    table = doc.add_table(rows=1 + len(ods), cols=3)
    table.style = "Table Grid"
    table.autofit = False
    widths = [Cm(2.6), Cm(5.0), Cm(19.6)]
    for gc, w in zip(table._tbl.tblGrid.findall(qn("w:gridCol")), widths):
        gc.set(qn("w:w"), str(int(w.twips)))
    for row in table.rows:
        cant = OxmlElement("w:cantSplit")
        cant.set(qn("w:val"), "true")
        row._tr.get_or_add_trPr().append(cant)
        for cell, w in zip(row.cells, widths):
            cell.width = w
    for c, text in enumerate(H["cols"]):
        cell = table.rows[0].cells[c]
        _set_cell_color(cell, NAVY_HEX)
        _set_cell_borders(cell, NAVY_HEX)
        p = cell.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        _run(p, text, bold=True, size=10, color=WHITE)
    hdr = OxmlElement("w:tblHeader")
    hdr.set(qn("w:val"), "true")
    table.rows[0]._tr.get_or_add_trPr().append(hdr)

    month_cell = table.rows[1].cells[0].merge(table.rows[len(ods)].cells[0])
    _set_cell_borders(month_cell)
    month_cell.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
    _run(month_cell.paragraphs[0], re.sub(r"\s*20\d\d.*$", "", month).strip() or month, bold=True, size=10, color=NAVY)
    for i, (key, name) in enumerate(ods, start=1):
        row = table.rows[i]
        _set_cell_color(row.cells[1], LIGHT_BLUE_HEX)
        for cell in row.cells[1:]:
            _set_cell_borders(cell)
        _run(row.cells[1].paragraphs[0], name, bold=True, size=10, color=NAVY)
        _run(row.cells[2].paragraphs[0], plan["tasks"].get(key) or pf.FALLBACK[fl], size=10)
    for row in table.rows:
        for cell in row.cells:
            for p in cell.paragraphs:
                p.paragraph_format.line_spacing = 1.0
                p.paragraph_format.space_after = Pt(0)


def _infer_birth_and_age(child_entry, data: dict, group_str: str, lang: str, idx: int) -> tuple[str, str, str, str]:
    """Извлекает только предоставленные ФИО, год рождения, возраст и группу."""
    clean_group = group_str.strip() if group_str else ""
    if clean_group.lower() in {"", "автоматически", "автоматты", "automatic", "________________"}:
        clean_group = "________________"

    name = ""
    raw_by = ""
    raw_age = ""

    if isinstance(child_entry, dict):
        name = str(child_entry.get("name") or child_entry.get("child_name") or "").strip()
        raw_by = str(child_entry.get("birth_year") or child_entry.get("birth_date") or "").strip()
        raw_age = str(child_entry.get("age") or "").strip()
        if child_entry.get("group") or child_entry.get("class_name"):
            g_cand = str(child_entry.get("group") or child_entry.get("class_name")).strip()
            if g_cand and g_cand.lower() not in {"автоматически", "автоматты", "automatic"}:
                clean_group = g_cand
    elif isinstance(child_entry, (list, tuple)):
        name = str(child_entry[0]).strip() if len(child_entry) > 0 else ""
        raw_by = str(child_entry[1]).strip() if len(child_entry) > 1 else ""
        raw_age = str(child_entry[2]).strip() if len(child_entry) > 2 else ""
    else:
        name = str(child_entry or "").strip()

    if not raw_by and data.get("birth_year"):
        raw_by = str(data.get("birth_year")).strip()
    if not raw_age and data.get("age"):
        raw_age = str(data.get("age")).strip()
    if not raw_by and not raw_age and data.get("birth_year_age"):
        bya = str(data.get("birth_year_age")).strip()
        ym = re.search(r"\b(20\d{2})\b", bya)
        if ym:
            raw_by = ym.group(1)
        am = re.search(r"\b([1-7])\s*(?:жас|лет|год|г\.|y)", bya, re.I)
        if am:
            raw_age = am.group(1)

    # Не выводим возраст из одного года рождения: без даты рождения он может
    # быть неточным в течение учебного года.
    birth_year = "________________"
    age = "________________"
    ym = re.search(r"\b(20\d{2})\b", raw_by)
    if ym:
        birth_year = ym.group(1)
    am = re.search(r"\b([1-7])\b", raw_age)
    if am:
        age = am.group(1)

    if lang == "kz":
        by_str = f"{birth_year} жыл" if birth_year != "________________" else birth_year
        age_str = f"{age} жас" if age != "________________" else age
    elif lang == "en":
        by_str = birth_year
        age_str = f"{age} years" if age != "________________" else age
    else:
        by_str = f"{birth_year} г." if birth_year != "________________" else birth_year
        age_num = int(age) if age.isdigit() else 0
        age_word = "года" if age_num in (2, 3, 4) else "лет"
        age_str = f"{age} {age_word}" if age != "________________" else age

    return name or "________________", by_str, age_str, clean_group


def _add_development_monitoring(doc, data: dict):
    """Генерирует Индивидуальные карты развития детей (Баланың жеке даму картасы)
    строго по структуре эталона Жеке даму картасы.docx (альбомная ориентация, 7x5 таблица)."""
    lang = data.get("lang", "ru")
    if lang not in ("ru", "kz", "en"):
        lang = "ru"

    # Учебный год
    raw_period = str(data.get("school_year") or data.get("period") or "").strip()
    ym = re.search(r"20\d{2}\s*[–\-/]\s*20\d{2}", raw_period)
    school_year = re.sub(r"\s*[–/-]\s*", "–", ym.group(0)) if ym else "2026–2027"

    group_raw = str(data.get("group") or data.get("age_group") or "").strip()

    # Проверяем, нужен ли пустой бланк
    obs_raw = str(data.get("observations") or "").strip().lower()
    raw_children_field = data.get("children")
    is_blank = obs_raw in {"пустой", "бос", "blank", "empty"} or (
        isinstance(raw_children_field, str) and raw_children_field.strip().lower() in {"пустой", "бос", "blank", "empty"}
    )

    # Собираем список детей (из БД, из параметров или из эталонного списка)
    children_entries = []
    if data.get("children_records"):
        children_entries = list(data["children_records"])
    elif data.get("child_name") or data.get("student_name"):
        c_name = str(data.get("child_name") or data.get("student_name")).strip()
        if c_name and c_name.lower() not in {"автоматически", "автоматты", "automatic"}:
            children_entries = [c_name]
    elif isinstance(raw_children_field, list) and raw_children_field:
        if all(x == "—" for x in raw_children_field):
            is_blank = True
            children_entries = ["________________"]
        else:
            children_entries = [x for x in raw_children_field if str(x).strip()]
    elif isinstance(raw_children_field, str) and raw_children_field.strip():
        rc = raw_children_field.strip()
        if rc.lower() not in {"автоматически", "автоматты", "automatic", "пустой", "бос", "blank", "empty"}:
            children_entries = [x.strip() for x in rc.replace("\n", ",").split(",") if x.strip()]

    if not children_entries:
        children_entries = ["________________"]

    title_text = {
        "kz": f"{school_year} оқу жылындағы Баланың жеке даму картасы",
        "ru": f"Индивидуальная карта развития ребёнка на {school_year} учебный год",
        "en": f"Child's Individual Development Card for the {school_year} academic year",
    }[lang]

    headers = [
        _label("monitoring_competencies", lang),
        _label("monitoring_initial", lang),
        _label("monitoring_intermediate", lang),
        _label("monitoring_final", lang),
        _label("monitoring_conclusion", lang),
    ]

    competencies = [
        _label("monitoring_physical", lang),
        _label("monitoring_communication", lang),
        _label("monitoring_cognitive", lang),
        _label("monitoring_creative_research", lang),
        _label("monitoring_social_emotional", lang),
    ]

    legend_text = {
        "kz": (
            "Дағдыларды меңгеру деңгейлері: "
            "1-деңгей – бала белгілі бір қимыл мен біліктерді жаңғырта алады (1-3 ұпай) "
            "2 – деңгей – бала не істеп жатқанын түсінеді, белгілі білім қорына ие (4 – 6 ұпай) "
            "3 – деңгей – бала өзінің білетінін және жасай алатынын қолданады, білімін өз бетінше және шығармашылықпен қолдана алады (7 – 10 ұпай)"
        ),
        "ru": (
            "Уровни овладения навыками: "
            "1-уровень – ребенок может воспроизводить отдельные действия и умения (1-3 балла) "
            "2 – уровень – ребенок понимает, что делает, обладает определенным запасом знаний (4 – 6 баллов) "
            "3 – уровень – ребенок применяет то, что знает и умеет, самостоятельно и творчески использует знания (7 – 10 баллов)"
        ),
        "en": (
            "Skill mastery levels: "
            "Level 1 – the child can reproduce certain actions and skills (1-3 points) "
            "Level 2 – the child understands what they are doing and has a certain stock of knowledge (4 – 6 points) "
            "Level 3 – the child applies what they know and can do, using knowledge independently and creatively (7 – 10 points)"
        ),
    }[lang]

    col_widths = [Cm(4.55), Cm(6.32), Cm(5.07), Cm(5.07), Cm(5.06)]
    custom_rows = data.get("rows") or []
    if not isinstance(custom_rows, (list, tuple)):
        custom_rows = []

    for idx, entry in enumerate(children_entries):
        if idx > 0:
            doc.add_page_break()

        c_name, c_by, c_age, c_group = _infer_birth_and_age(entry, data, group_raw, lang, idx)

        _para(
            doc,
            title_text,
            align=WD_ALIGN_PARAGRAPH.CENTER,
            bold=True,
            size=12,
            space_before=0,
            space_after=2,
            keep_with_next=True,
        )

        meta_text = {
            "kz": f"Баланың аты-жөні: {c_name}  Туған жылы: {c_by}\nБаланың жасы: {c_age}     Тобы: {c_group}",
            "ru": f"ФИО ребёнка: {c_name}  Год рождения: {c_by}\nВозраст ребёнка: {c_age}     Группа: {c_group}",
            "en": f"Child's full name: {c_name}  Birth year: {c_by}\nChild's age: {c_age}     Group: {c_group}",
        }[lang]
        _para(
            doc,
            meta_text,
            align=WD_ALIGN_PARAGRAPH.CENTER,
            bold=True,
            size=12,
            space_before=0,
            space_after=4,
            keep_with_next=True,
        )

        table = doc.add_table(rows=7, cols=5)
        table.style = "Table Grid"

        # Шапка таблицы (Row 0)
        for c_idx, h_text in enumerate(headers):
            cell = table.rows[0].cells[c_idx]
            cell.width = col_widths[c_idx]
            p = cell.paragraphs[0]
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            _run(p, h_text, bold=True, size=11)

        # Строки компетентностей (Rows 1..5)
        for r_idx, comp_name in enumerate(competencies, start=1):
            row_cells = table.rows[r_idx].cells
            for c_idx in range(5):
                row_cells[c_idx].width = col_widths[c_idx]

            p0 = row_cells[0].paragraphs[0]
            p0.alignment = WD_ALIGN_PARAGRAPH.CENTER
            _run(p0, comp_name, bold=True, size=11)

            if not is_blank and r_idx - 1 < len(custom_rows):
                row_data = custom_rows[r_idx - 1]
                if isinstance(row_data, (list, tuple)) and len(row_data) >= 4:
                    c1, c2, c3, c4 = row_data[:4]
                else:
                    continue
                for c_idx, val in enumerate((c1, c2, c3, c4), start=1):
                    p = row_cells[c_idx].paragraphs[0]
                    p.alignment = WD_ALIGN_PARAGRAPH.CENTER if c_idx == 4 else WD_ALIGN_PARAGRAPH.LEFT
                    _run(p, val, size=11)

        # Нижняя строка (Row 6) — объединённая легенда уровней
        merged_cell = table.rows[6].cells[0].merge(table.rows[6].cells[4])
        p_leg = merged_cell.paragraphs[0]
        p_leg.alignment = WD_ALIGN_PARAGRAPH.LEFT
        _run(p_leg, legend_text, bold=True, size=10)



def _parse_content(doc, content: str):
    lines = content.split("\n")

    def is_section(s):
        if not s or len(s) < 3: return False
        if re.match(r'^(\d+\.|[IVX]+\.)\s+', s): return True
        no_punct = re.sub(r'[^a-zA-Zа-яёА-ЯЁіІқҚғҒүҮұҰіәӘһҺ]', '', s)
        return (len(no_punct) > 2
                and no_punct == no_punct.upper()
                and no_punct.upper() != no_punct.lower())

    def is_sub(s):
        return (s.endswith(":") and 4 < len(s) < 80
                and not s.startswith(("-","•","*","–")))

    def is_bullet(s):
        return s.startswith(("- ","• ","* ","– ","· "))

    def is_sig(s):
        kw = ["подпись","директор","учитель","кл.рук","дата:","м.п.",
              "классный руководитель","қолы","мұғалім","күні:",
              "мектеп директоры","___/",
              "signature","director","teacher","head of","date:","seal","staff member",
              "меңгеруші","тәрбиеші","заведующ","воспитатель"]
        return any(k in s.lower() for k in kw)

    def is_table(s):
        return s.count("|") >= 2

    prev_empty = False
    i = 0
    while i < len(lines):
        s = lines[i].strip()

        from handlers.rag_base import is_ai_disclaimer
        if is_ai_disclaimer(s):
            i += 1
            continue

        if not s:
            if not prev_empty:
                p = doc.add_paragraph()
                p.paragraph_format.space_after = Pt(3)
            prev_empty = True
            i += 1
            continue
        prev_empty = False

        # Таблица Markdown
        if is_table(s):
            tbl_lines = []
            while i < len(lines) and (is_table(lines[i]) or
                  re.match(r'^\s*\|[\s\-:]+\|', lines[i])):
                raw = lines[i].strip()
                if not re.match(r'^\|[\s\-:]+\|', raw):
                    tbl_lines.append(raw)
                i += 1
            if tbl_lines:
                _add_table(doc, tbl_lines)
            continue

        # Заголовок раздела — синяя плашка + полоска
        if is_section(s):
            doc.add_paragraph().paragraph_format.space_after = Pt(4)
            p = doc.add_paragraph()
            p.paragraph_format.space_before   = Pt(8)
            p.paragraph_format.space_after    = Pt(4)
            p.paragraph_format.left_indent    = Cm(0.3)
            p.paragraph_format.keep_with_next = True
            _add_paragraph_border_left(p, BLUE_HEX, "20")
            # Светло-голубой фон через shading параграфа
            pPr = p._p.get_or_add_pPr()
            shd = OxmlElement("w:shd")
            shd.set(qn("w:val"),   "clear")
            shd.set(qn("w:color"), "auto")
            shd.set(qn("w:fill"),  LIGHT_BLUE_HEX)
            pPr.append(shd)
            r = p.add_run("  " + s)
            r.font.name      = FONT_MAIN
            r.font.size      = Pt(FONT_SIZE_MAIN)
            r.font.bold      = True
            r.font.color.rgb = NAVY
            i += 1
            continue

        # Подзаголовок
        if is_sub(s):
            p = _para(doc, s, bold=True, color=GRAY,
                      space_before=6, space_after=3,
                      keep_with_next=True)
            i += 1
            continue

        # Буллет
        if is_bullet(s):
            text = re.sub(r'^[-•*–·]\s+', '', s)
            p = doc.add_paragraph()
            p.paragraph_format.left_indent       = Cm(1.25)
            p.paragraph_format.first_line_indent = Cm(-0.5)
            p.paragraph_format.space_after        = Pt(2)
            bullet_run = p.add_run("▸  ")
            bullet_run.font.name      = "Arial"
            bullet_run.font.size      = Pt(11)
            bullet_run.font.color.rgb = BLUE
            text_run = p.add_run(text)
            text_run.font.name      = FONT_MAIN
            text_run.font.size      = Pt(FONT_SIZE_MAIN)
            text_run.font.color.rgb = BLACK
            i += 1
            continue

        # Подпись: только в конце документа или с линией для подписи. Раньше «Директору СШ №5»,
        # «ФИО учителя: …» и «Дата: …» в шапке тоже серели как подписи.
        if is_sig(s) and ("__" in s or i >= len(lines) * 0.75):
            p = _para(doc, s, color=GRAY,
                      space_before=3, space_after=3)
            i += 1
            continue

        # Обычный абзац
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        p.paragraph_format.first_line_indent = Cm(1.25)
        p.paragraph_format.space_after        = Pt(3)
        r = p.add_run(s)
        r.font.name      = FONT_MAIN
        r.font.size      = Pt(FONT_SIZE_MAIN)
        r.font.color.rgb = BLACK
        i += 1


def _add_table(doc, lines: list):
    """Красивая таблица с синей шапкой и чередующимися строками"""
    rows_data = []
    for line in lines:
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        rows_data.append(cells)

    if not rows_data:
        return

    max_cols = max(len(r) for r in rows_data)
    rows_data = [r + [""] * (max_cols - len(r)) for r in rows_data]

    table = doc.add_table(rows=len(rows_data), cols=max_cols)
    table.style = "Table Grid"

    # Ширина колонок
    page_width_cm = 21.0 - 3.0 - 1.5  # A4 - поля
    col_width = Cm(page_width_cm / max_cols)
    for row in table.rows:
        for cell in row.cells:
            cell.width = col_width

    for r_idx, row_data in enumerate(rows_data):
        is_header = (r_idx == 0)
        is_even   = (r_idx % 2 == 0)
        bg = NAVY_HEX if is_header else ("EBF3FB" if is_even else "FFFFFF")

        for c_idx, cell_text in enumerate(row_data):
            cell = table.rows[r_idx].cells[c_idx]
            _set_cell_color(cell, bg)
            _set_cell_borders(cell, "C8D8E8" if not is_header else NAVY_HEX)
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER

            # Очищаем дефолтный параграф
            for para in cell.paragraphs:
                for run in para.runs:
                    run.text = ""

            p = cell.paragraphs[0]
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER if is_header else WD_ALIGN_PARAGRAPH.LEFT
            p.paragraph_format.space_before = Pt(4)
            p.paragraph_format.space_after  = Pt(4)

            r = p.add_run(cell_text)
            r.font.name      = FONT_MAIN
            r.font.size      = Pt(11)
            r.font.bold      = is_header
            r.font.color.rgb = WHITE if is_header else BLACK

    doc.add_paragraph().paragraph_format.space_after = Pt(6)
