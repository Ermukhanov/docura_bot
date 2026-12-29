"""Раздел заведующей: готовность садика к лицензии. Без ИИ, API не тратит.

Источник: приказ Министра просвещения РК № 473 от 24.11.2022 с изменениями
приказа № 268 от 27.11.2025 (раздел 8, пункты 73–82, действует с 01.01.2027).
При изменении приказа правим ITEMS и REVISION.
"""
import logging
import math
import os
import re
import tempfile
from datetime import datetime

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

logger = logging.getLogger(__name__)

REVISION = {
    "ru": "Приказ № 473 от 24.11.2022 с изменениями приказа № 268 от 27.11.2025, пункты 73–82.",
    "kz": "24.11.2022 № 473 бұйрық, 27.11.2025 № 268 бұйрықпен енгізілген өзгерістермен, 73–82-тармақтар.",
}

# id, пункт, {язык: (название, что требуется, чем подтвердить, примечание)}
ITEMS = [
    ("plans", 73, {
        "ru": ("Планы и карты развития",
               "Рабочие учебные планы соответствуют типовым.",
               "Перспективные планы по каждой возрастной группе, циклограммы, карты развития детей. Всё утверждено руководителем.",
               "Эти документы можно сделать здесь: «Создать документ»."),
        "kz": ("Жоспарлар мен даму карталары",
               "Жұмыс оқу жоспарлары үлгілік жоспарларға сәйкес келеді.",
               "Әр жас тобына перспективалық жоспарлар, циклограммалар, балалардың даму карталары. Барлығын басшы бекіткен.",
               "Бұл құжаттарды осында жасауға болады: «Құжат жасау».")}),
    ("staff", 74, {
        "ru": ("Педагоги",
               "Педагогическое образование по дошкольному профилю или переподготовка. Не менее 75% педагогов работают у вас по основному месту, не менее 20% имеют категорию.",
               "Сведения о кадрах по форме приложения 1.",
               "Правило о 20% не касается садиков, где меньше двух групп."),
        "kz": ("Педагогтер",
               "Мектепке дейінгі бейін бойынша педагогикалық білім немесе қайта даярлау. Педагогтердің кемінде 75%-ы үшін негізгі жұмыс орны сіздің балабақша, кемінде 20%-ының санаты бар.",
               "1-қосымшадағы нысан бойынша кадрлар туралы мәлімет.",
               "20% талабы екі топтан аз балабақшаларға қолданылмайды.")}),
    ("materials", 75, {
        "ru": ("Методические и игровые материалы",
               "Учебно-методические комплексы, дидактические и игровые материалы по нормам.",
               "Сведения о фонде литературы по форме приложения 2.", ""),
        "kz": ("Әдістемелік және ойын материалдары",
               "Нормаларға сай оқу-әдістемелік кешендер, дидактикалық және ойын материалдары.",
               "2-қосымшадағы нысан бойынша әдебиет қоры туралы мәлімет.", "")}),
    ("medical", 76, {
        "ru": ("Медицинский пункт",
               "Медицинский кабинет, лицензия на медицинскую деятельность и договор с медицинской организацией.",
               "Сведения по форме приложения 3 и копия договора.",
               "Для садиков до трёх групп есть исключение. Как оно применяется к вам, уточните в департаменте."),
        "kz": ("Медициналық пункт",
               "Медициналық кабинет, медициналық қызметке лицензия және медициналық ұйыммен шарт.",
               "3-қосымшадағы нысан бойынша мәлімет және шарттың көшірмесі.",
               "Үш топқа дейінгі балабақшаларға ерекше жағдай қарастырылған. Сізге қалай қолданылатынын департаменттен нақтылаңыз.")}),
    ("food", 77, {
        "ru": ("Питание",
               "Пищеблок соответствует санитарным правилам.",
               "Сведения по форме приложения 4 и санитарно-эпидемиологическое заключение на пищеблок.", ""),
        "kz": ("Тамақтану",
               "Ас блогы санитариялық қағидаларға сай.",
               "4-қосымшадағы нысан бойынша мәлімет және ас блогына санитариялық-эпидемиологиялық қорытынды.", "")}),
    ("premises", 78, {
        "ru": ("Помещение",
               "Помещение в собственности, управлении или аренде не менее 5 лет. Соблюдены санитарные правила и пожарная безопасность.",
               "Документы о собственности или договор аренды, санитарное заключение на каждое здание, акт пожарной проверки, форма приложения 5.",
               "Новым садикам нужны ещё пожарный аудит и акт ввода в эксплуатацию."),
        "kz": ("Ғимарат",
               "Ғимарат меншікте, басқаруда немесе кемінде 5 жылға жалға алынған. Санитариялық қағидалар мен өрт қауіпсіздігі сақталған.",
               "Меншік құжаттары немесе жалға алу шарты, әр ғимаратқа санитариялық қорытынды, өрт қауіпсіздігін тексеру актісі, 5-қосымшадағы нысан.",
               "Жаңа балабақшаларға өрт аудиті мен пайдалануға беру актісі де қажет.")}),
    ("equipment", 79, {
        "ru": ("Оборудование и безопасность",
               "Мебель и оборудование по нормам, гардероб, кровати для дневного сна, санузлы, средства охраны, сайт в зоне edu.kz.",
               "Сведения по формам приложений 5 и 6.",
               "Мини-центрам неполного дня и группам предшкольной подготовки кровати не обязательны."),
        "kz": ("Жабдық және қауіпсіздік",
               "Нормаларға сай жиһаз бен жабдық, киім ілетін орын, күндізгі ұйқыға арналған төсектер, санитариялық тораптар, күзет құралдары, edu.kz аймағындағы сайт.",
               "5 және 6-қосымшалардағы нысандар бойынша мәлімет.",
               "Жарты күндік шағын орталықтар мен мектепалды даярлық топтарына төсек міндетті емес.")}),
    ("training", 80, {
        "ru": ("Повышение квалификации",
               "Педагоги проходят курсы по профилю не реже раза в 3 года, не менее 36 часов. Руководитель проходит курсы по менеджменту в образовании.",
               "Сведения по форме приложения 8, сертификаты.", ""),
        "kz": ("Біліктілікті арттыру",
               "Педагогтер бейіні бойынша курсты 3 жылда кемінде бір рет, кемінде 36 сағат өтеді. Басшы білім берудегі менеджмент курсынан өтеді.",
               "8-қосымшадағы нысан бойынша мәлімет, сертификаттар.", "")}),
    ("digital", 81, {
        "ru": ("Цифровая система и НОБД",
               "Есть цифровая система управления, данные в ней актуальны и совпадают с НОБД.",
               "Сведения по форме приложения 6.", ""),
        "kz": ("Цифрлық жүйе және ҰБДҚ",
               "Цифрлық басқару жүйесі бар, ондағы деректер өзекті және ҰБДҚ-мен сәйкес келеді.",
               "6-қосымшадағы нысан бойынша мәлімет.", "")}),
    ("inclusion", 82, {
        "ru": ("Условия для детей с особыми потребностями",
               "Созданы условия для детей с особыми образовательными потребностями.",
               "Сведения по форме приложения 5.", ""),
        "kz": ("Ерекше қажеттілігі бар балаларға жағдай",
               "Ерекше білім беруге қажеттілігі бар балаларға жағдай жасалған.",
               "5-қосымшадағы нысан бойынша мәлімет.", "")}),
]
ITEM = {i[0]: i for i in ITEMS}
ICON = {"ok": "✅", "wip": "🟡", "no": "❌"}
WORD = {
    "ru": {"ok": "Готово", "wip": "В работе", "no": "Нет", None: "Не отмечено"},
    "kz": {"ok": "Дайын", "wip": "Жасалуда", "no": "Жоқ", None: "Белгіленбеген"},
}


def staff_result(total: int, main: int, category: int) -> dict:
    """Сколько педагогов не хватает до 75% по основному месту и 20% с категорией."""
    if total < 1 or min(main, category) < 0 or max(main, category) > total or total > 500:
        raise ValueError("bad staff numbers")
    # целые числа, чтобы не ошибиться на округлении
    need_main, need_cat = math.ceil(total * 75 / 100), math.ceil(total * 20 / 100)
    return {"total": total, "main": main, "category": category,
            "need_main": max(0, need_main - main), "need_cat": max(0, need_cat - category)}


def staff_text(r: dict, lang: str) -> str:
    pm, pc = r["main"] * 100 // r["total"], r["category"] * 100 // r["total"]
    if lang == "kz":
        a = "жеткілікті" if not r["need_main"] else f"тағы {r['need_main']} педагог керек"
        b = "жеткілікті" if not r["need_cat"] else f"тағы {r['need_cat']} педагог керек"
        return f"Негізгі жұмыс орны: {pm}% (кемінде 75%), {a}.\nСанаты бар: {pc}% (кемінде 20%), {b}."
    a = "хватает" if not r["need_main"] else f"не хватает педагогов: {r['need_main']}"
    b = "хватает" if not r["need_cat"] else f"не хватает педагогов: {r['need_cat']}"
    return f"Основное место работы: {pm}% (нужно от 75%), {a}.\nС категорией: {pc}% (нужно от 20%), {b}."


def build_report(state: dict, lang: str, school: str = "", director: str = "") -> str:
    """Word на 1–2 страницы: статус каждого пункта и чем его подтвердить."""
    from docx import Document
    from docx.enum.section import WD_ORIENT
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm
    from handlers.word_generator import _para, _run, _set_cell_color
    kz = lang == "kz"
    doc = Document()
    s = doc.sections[0]
    s.orientation, s.page_width, s.page_height = WD_ORIENT.LANDSCAPE, Cm(29.7), Cm(21.0)
    s.left_margin = s.right_margin = Cm(1.8)
    s.top_margin = s.bottom_margin = Cm(1.5)
    _para(doc, "Лицензияға дайындық: өзін-өзі тексеру" if kz else "Готовность к лицензии: самопроверка",
          align=WD_ALIGN_PARAGRAPH.CENTER, bold=True, size=16, space_after=4)
    head = ", ".join(x for x in (school, datetime.now().strftime("%d.%m.%Y")) if x)
    _para(doc, head, align=WD_ALIGN_PARAGRAPH.CENTER, size=12, space_after=8)
    items = state.get("items", {})
    done = sum(v == "ok" for v in items.values())
    _para(doc, (f"Дайын: {len(ITEMS)} тармақтың {done}-і" if kz else f"Готово пунктов: {done} из {len(ITEMS)}"),
          bold=True, size=12, space_after=6)
    cols = (["Тармақ", "Талап", "Немен растау керек", "Күйі"] if kz else ["Пункт", "Требование", "Чем подтвердить", "Статус"])
    widths = [2.1, 10.9, 9.7, 3.4]
    table = doc.add_table(rows=1, cols=4)
    table.style = "Table Grid"
    table.autofit = False
    repeat = OxmlElement("w:tblHeader")
    repeat.set(qn("w:val"), "true")
    table.rows[0]._tr.get_or_add_trPr().append(repeat)

    def fill(cell, text, bold=False, size=11):
        _run(cell.paragraphs[0], text, bold=bold, size=size)
    for c, text in zip(table.rows[0].cells, cols):
        fill(c, text, True)
        _set_cell_color(c, "DCE8F5")
    for key, num, tx in ITEMS:
        title, need, proof, _note = tx["kz" if kz else "ru"]
        st = items.get(key)
        row = table.add_row()
        split = OxmlElement("w:cantSplit")
        row._tr.get_or_add_trPr().append(split)
        c = row.cells
        fill(c[0], str(num))
        fill(c[1], title + ". ", True)
        _run(c[1].paragraphs[0], need, size=11)
        fill(c[2], proof)
        fill(c[3], WORD["kz" if kz else "ru"][st], True)
        _set_cell_color(c[3], {"ok": "DDF2E1", "wip": "FFF3CF", "no": "FADCDC"}.get(st, "EEEEEE"))
    for col, w in zip(table.columns, widths):  # сетка таблицы: без неё LibreOffice и телефоны делят поровну
        col.width = Cm(w)
    for row in table.rows:
        for cell, w in zip(row.cells, widths):
            cell.width = Cm(w)
    if state.get("staff"):
        _para(doc, "Кадрлар есебі" if kz else "Расчёт по кадрам", bold=True, size=12, space_before=10, keep_with_next=True)
        for line in staff_text(state["staff"], lang).split("\n"):
            _para(doc, line, size=12, space_after=0, keep_with_next=True)
    _para(doc, (f"Басшы: {director or '____________________'}  ____________" if kz
                else f"Руководитель: {director or '____________________'}  ____________"), size=12, space_before=12)
    _para(doc, REVISION["kz" if kz else "ru"] + (" Бұл ішкі тексеріс, ресми қорытынды емес. Өтініш берер алдында бұйрықтың қолданыстағы мәтінін қараңыз."
          if kz else " Это внутренняя самопроверка, а не официальное заключение. Перед подачей сверьтесь с действующим текстом приказа."),
          italic=True, size=9, space_before=8)
    fd, path = tempfile.mkstemp(prefix="docura_license_", suffix=".docx")
    os.close(fd)
    doc.save(path)
    return path


class LicenseCheckHandler:
    def __init__(self, db):
        self.db = db

    async def _ctx(self, update):
        uid = update.effective_user.id
        user = await self.db.get_user(uid) or {}
        code = user.get("lang") or getattr(update.effective_user, "language_code", None)
        return uid, user, ("kz" if code in ("kz", "kk") else "ru")

    @staticmethod
    def _list(state, lang, menu=True):
        kz, items = lang == "kz", state["items"]
        done = sum(v == "ok" for v in items.values())
        text = ((f"🏫 Лицензияға дайындық\n\nДайын: {len(ITEMS)} тармақтың {done}-і.\n"
                 "Тармақты ашып, күйін белгілеңіз. Соңында Word есебін аласыз: не дайын, не жетіспейді.\n\n") if kz else
                (f"🏫 Готовность к лицензии\n\nГотово: {done} из {len(ITEMS)}.\n"
                 "Откройте пункт и отметьте, что уже есть. В конце получите отчёт в Word: что готово и чего не хватает.\n\n"))
        text += REVISION[lang]
        kb = [[InlineKeyboardButton(f"{ICON.get(items.get(k), '▫️')} {tx[lang][0]}", callback_data=f"lic_i_{k}")] for k, _n, tx in ITEMS]
        kb.append([InlineKeyboardButton("🧮 Кадрларды есептеу" if kz else "🧮 Посчитать кадры", callback_data="lic_staff")])
        if items:
            kb.append([InlineKeyboardButton("📄 Word есебін алу" if kz else "📄 Получить отчёт в Word", callback_data="lic_report")])
        if menu:  # пришла с сайта без регистрации — главного меню у неё ещё нет
            kb.append([InlineKeyboardButton("🏠 Басты мәзір" if kz else "🏠 Главное меню", callback_data="menu_main")])
        return text, InlineKeyboardMarkup(kb)

    @staticmethod
    def _item(key, state, lang):
        kz = lang == "kz"
        _k, num, tx = ITEM[key]
        title, need, proof, note = tx[lang]
        st = state["items"].get(key)
        text = f"{title} ({num}-тармақ)\n\n" if kz else f"{title} (пункт {num})\n\n"
        text += (f"Талап: {need}\n\nНемен растау керек: {proof}" if kz else f"Что нужно: {need}\n\nЧем подтвердить: {proof}")
        if note:
            text += f"\n\n{note}"
        text += f"\n\n{'Қазір' if kz else 'Сейчас'}: {WORD[lang][st]}"
        kb = [[InlineKeyboardButton(f"{ICON[s]} {WORD[lang][s]}", callback_data=f"lic_s_{key}_{s}") for s in ("ok", "wip", "no")]]
        if key == "staff":
            kb.append([InlineKeyboardButton("🧮 Кадрларды есептеу" if kz else "🧮 Посчитать кадры", callback_data="lic_staff")])
        kb.append([InlineKeyboardButton("◀️ Тізімге" if kz else "◀️ К списку", callback_data="lic_list")])
        return text, InlineKeyboardMarkup(kb)

    async def command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        uid, user, lang = await self._ctx(update)
        context.user_data["step"] = None
        text, kb = self._list(await self.db.get_license_state(uid), lang, bool(user.get("role")))
        await update.effective_message.reply_text(text, reply_markup=kb)

    async def callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        query = update.callback_query
        await query.answer()
        uid, user, lang = await self._ctx(update)
        kz, data = lang == "kz", query.data
        context.user_data["step"] = None
        state = await self.db.get_license_state(uid)
        if data.startswith("lic_s_"):
            key, _, status = data[len("lic_s_"):].rpartition("_")
            if key not in ITEM or status not in ICON:
                return
            state["items"][key] = status
            await self.db.save_license_state(uid, state)
            # сразу следующий неотмеченный пункт после текущего, потом с начала
            order = [i[0] for i in ITEMS]
            pos = order.index(key)
            nxt = next((k for k in order[pos + 1:] + order[:pos] if k not in state["items"]), None)
            text, kb = self._item(nxt, state, lang) if nxt else self._list(state, lang, bool(user.get("role")))
        elif data.startswith("lic_i_") and data[len("lic_i_"):] in ITEM:
            text, kb = self._item(data[len("lic_i_"):], state, lang)
        elif data == "lic_staff":
            context.user_data["step"] = "lic_staff"
            text = ("Үш санды бос орын арқылы жазыңыз:\n1) барлық педагог саны\n2) негізгі жұмыс орны сізде\n3) санаты бар\n\nМысалы: 10 8 3" if kz else
                    "Напишите три числа через пробел:\n1) сколько всего педагогов\n2) у скольких вы основное место работы\n3) сколько с категорией\n\nНапример: 10 8 3")
            kb = InlineKeyboardMarkup([[InlineKeyboardButton("◀️ Тізімге" if kz else "◀️ К списку", callback_data="lic_list")]])
        elif data == "lic_report":
            path = build_report(state, lang, (user.get("school") or "").strip(), (user.get("director") or "").strip())
            try:
                with open(path, "rb") as f:
                    await query.message.reply_document(
                        f, filename="Лицензияға дайындық.docx" if kz else "Готовность к лицензии.docx",
                        caption=("Есеп дайын. Тармақтарды өзгертсеңіз, жаңасын алыңыз." if kz else
                                 "Отчёт готов. Когда что-то изменится, отметьте пункт и получите новый."))
            finally:
                os.remove(path)
            return
        else:
            text, kb = self._list(state, lang, bool(user.get("role")))
        try:
            await query.edit_message_text(text, reply_markup=kb)
        except Exception as exc:
            if "not modified" not in str(exc).lower():  # повторное нажатие той же кнопки
                raise

    async def handle_text(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        uid, _user, lang = await self._ctx(update)
        kz = lang == "kz"
        nums = [int(n) for n in re.findall(r"\d{1,4}", update.effective_message.text or "")]
        back = InlineKeyboardMarkup([[InlineKeyboardButton("◀️ Тізімге" if kz else "◀️ К списку", callback_data="lic_list")]])
        try:
            if len(nums) != 3:
                raise ValueError("need three numbers")
            result = staff_result(*nums)
        except ValueError:
            await update.effective_message.reply_text(
                "Үш сан керек, екінші және үшінші сан біріншіден аспауы тиіс. Мысалы: 10 8 3" if kz else
                "Нужны три числа, второе и третье не больше первого. Например: 10 8 3", reply_markup=back)
            return
        context.user_data["step"] = None
        state = await self.db.get_license_state(uid)
        state["staff"] = result
        await self.db.save_license_state(uid, state)
        await update.effective_message.reply_text(staff_text(result, lang), reply_markup=back)
