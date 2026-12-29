import re
"""
Docura.kz — AI-агент с памятью
Загружает расписание/режим дня, помнит контекст, предлагает нужные документы
"""
import json
import base64
import tempfile
import os
from datetime import datetime
from handlers.chat_utils import now_local
import anthropic
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes
from telegram.constants import ParseMode
from database import Database, format_lesson


MENU_BTN = lambda lang: InlineKeyboardButton(
    "🏠 " + ("Главное меню" if lang == "ru" else "Басты мәзір"),
    callback_data="menu_main"
)


class AgentHandler:
    def __init__(self, db: Database, api_key: str):
        self.db      = db
        self.api_key = api_key

    # ══════════════════════════════════════════════════════
    # ЗАГРУЗКА РАСПИСАНИЯ / РЕЖИМА ДНЯ
    # ══════════════════════════════════════════════════════

    async def show_schedule_menu(self, update_or_query, context, lang, is_kg=False):
        """Меню управления расписанием (для сада — режим дня и занятия по группе)"""
        user_id = update_or_query.from_user.id if hasattr(update_or_query, "from_user") else update_or_query.message.chat_id
        if not await self.db.has_seen_section(user_id, "schedule"):
            intro = (
                "📅 *Добро пожаловать в раздел Расписание!*\n\n"
                "Здесь вы можете загрузить своё расписание уроков или режим дня группы.\n\n"
                "После загрузки бот будет:\n"
                "✅ Автоматически подставлять данные в документы\n"
                "✅ Напоминать о нужных документах по расписанию\n"
                "✅ Предлагать создать КСП перед уроком\n\n"
                "Загрузите фото расписания или введите текстом 👇"
            ) if lang == "ru" else (
                "📅 *Кесте бөліміне қош келдіңіз!*\n\n"
                "Мұнда сабақ кестеңізді немесе топтың күн тәртібін жүктей аласыз.\n\n"
                "Жүктегеннен кейін бот:\n"
                "✅ Деректерді автоматты құжаттарға қосады\n"
                "✅ Кесте бойынша құжаттарды еске салады\n\n"
                "Кесте суретін жіберіңіз немесе мәтінмен жазыңыз 👇"
            )
            await update_or_query.message.reply_text(intro, parse_mode=ParseMode.MARKDOWN)
            await self.db.mark_section_seen(user_id, "schedule")
        if is_kg:
            text = (
                "📅 *Режим дня и сетка занятий*\n"
                "━━━━━━━━━━━━━━━━━━━━\n"
                "Загрузите расписание занятий вашей группы — ИИ-ассистент будет автоматически "
                "подставлять нужные данные в циклограммы, КСП и карты развития.\n\n"
                "🤖 *Интеллектуальные функции:*\n"
                "• Бот следит за режимом дня группы\n"
                "• В пятницу вечером предложит циклограмму на следующую неделю\n\n"
                "Способы загрузки:\n"
                "📸 Фото расписания группы (стенд или журнал)\n"
                "✍️ Текстовый ввод (например: _Понедельник: Развитие речи, Музыка_)"
            ) if lang == "ru" else (
                "📅 *Күн тәртібі мен сабақтар кестесі*\n"
                "━━━━━━━━━━━━━━━━━━━━\n"
                "Тобыңыздың сабақ кестесін жүктеңіз — ЖИ-көмекші деректерді циклограммаларға, "
                "ҚМЖ-ға және даму карталарына автоматты түрде қосады.\n\n"
                "🤖 *Зияткерлік мүмкіндіктер:*\n"
                "• Бот топтың күн тәртібін бақылайды\n"
                "• Жұма күні кешке келесі аптаға циклограмма ұсынады\n\n"
                "Жүктеу жолдары:\n"
                "📸 Топ кестесінің фотосы (стенд немесе журнал)\n"
                "✍️ Мәтінмен енгізу (мысалы: _Дүйсенбі: Тіл дамыту, Музыка_)"
            )
        else:
            text = (
                "📅 *Расписание учебных занятий*\n"
                "━━━━━━━━━━━━━━━━━━━━\n"
                "Загрузите ваше расписание — ИИ-ассистент свяжет его с базой классов и КСП.\n\n"
                "🤖 *Интеллектуальные возможности:*\n"
                "• Каждый вечер бот присылает уроки на завтра — КСП к любому уроку в 1 нажатие\n"
                "• Автогенерация: пишете темы уроков одним сообщением — бот делает КСП на каждый\n"
                "• В чате всегда можно спросить: _«Что у меня завтра по расписанию?»_\n\n"
                "Способы добавления:\n"
                "📸 Фото расписания из учительской или журнала\n"
                "✍️ Текстовое описание по дням недели"
            ) if lang == "ru" else (
                "📅 *Сабақ кестесі және мониторинг*\n"
                "━━━━━━━━━━━━━━━━━━━━\n"
                "Кестеңізді жүктеңіз — ЖИ-көмекші оны сыныптар және ҚМЖ базасымен байланыстырады.\n\n"
                "🤖 *Зияткерлік мүмкіндіктер:*\n"
                "• Әр кеш сайын бот ертеңгі сабақтарды жібереді — кез келген сабаққа ҚМЖ бір басумен\n"
                "• Авто-жасау: тақырыптарды бір хабармен жазасыз — бот әр сабаққа ҚМЖ жасайды\n"
                "• Чаттан кез келген уақытта: _«Ертең қандай сабақтарым бар?»_ деп сұрай аласыз\n\n"
                "Қосу тәсілдері:\n"
                "📸 Кестенің фотосы\n"
                "✍️ Апта күндері бойынша мәтін"
            )

        photo_btn = ("📸 Фото или файл режима" if lang == "ru" else "📸 Сурет немесе файл") if is_kg \
            else ("📸 Фото или файл расписания" if lang == "ru" else "📸 Сурет немесе файл")
        view_btn = ("📋 Мой режим дня" if lang == "ru" else "📋 Менің күн тәртібім") if is_kg \
            else ("📋 Моё расписание" if lang == "ru" else "📋 Менің кестем")

        user = await self.db.get_user(user_id)
        auto_gen = bool(user.get("auto_generate")) if user else False
        auto_gen_btn = ("🤖 Автогенерация: " + ("ВКЛ ✅" if auto_gen else "ВЫКЛ ❌")) if lang == "ru" \
            else ("🤖 Авто-жасау: " + ("ҚОСУЛЫ ✅" if auto_gen else "ӨШІРУЛІ ❌"))

        kb = [
            [InlineKeyboardButton(photo_btn, callback_data="agent_schedule_photo")],
            [InlineKeyboardButton("✍️ Ввести текстом" if lang == "ru" else "✍️ Мәтінмен енгізу", callback_data="agent_schedule_text")],
            [InlineKeyboardButton(view_btn, callback_data="agent_schedule_view")],
            [InlineKeyboardButton(auto_gen_btn, callback_data="agent_autogen_toggle")],
            [MENU_BTN(lang)],
        ]
        if hasattr(update_or_query, 'edit_message_text'):
            await update_or_query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(kb), parse_mode=ParseMode.MARKDOWN)
        else:
            await update_or_query.message.reply_text(text, reply_markup=InlineKeyboardMarkup(kb), parse_mode=ParseMode.MARKDOWN)

    async def callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        query   = update.callback_query
        await query.answer()
        data    = query.data
        user_id = update.effective_user.id
        user    = await self.db.get_user(user_id)
        lang    = user.get("lang", "ru") if user else "ru"
        is_kg   = (user or {}).get("role") == "kindergarten"

        if data.startswith("agent_schedule") and (not user or not user.get("subscribed")):
            await query.edit_message_text(
                ("Режим дня доступен в PRO. Пришлите его один раз, и я буду напоминать о занятиях." if is_kg else "Расписание доступно в PRO. Пришлите его один раз, и я буду напоминать об уроках.")
                if lang == "ru" else
                "Бұл функция PRO тарифінде қолжетімді. Docura кестеңізді есте сақтап, құжаттар туралы еске салып, құжат жобасын алдын ала дайындауға көмектеседі.",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("⭐ Посмотреть PRO" if lang == "ru" else "⭐ PRO көру", callback_data="prof_sub")],
                    [InlineKeyboardButton("Пока не нужно" if lang == "ru" else "Қазір керек емес", callback_data="menu_main")],
                ])
            )
            return

        if data == "agent_schedule":
            await self.show_schedule_menu(query, context, lang, is_kg)

        elif data == "agent_schedule_photo":
            context.user_data["step"] = "agent_waiting_schedule_photo"
            kb = [[MENU_BTN(lang)]]
            prompt_text = (
                ("📸 Пришлите фото или документ (Word/PDF) режима дня — бот распознает его автоматически" if is_kg
                 else "📸 Пришлите фото или документ (Word/PDF) расписания — бот распознает его автоматически") if lang == "ru"
                else ("📸 Күн тәртібінің суретін немесе файлын (Word/PDF) жіберіңіз" if is_kg else "📸 Кесте суретін немесе файлын (Word/PDF) жіберіңіз")
            )
            await query.edit_message_text(prompt_text, reply_markup=InlineKeyboardMarkup(kb))

        elif data == "agent_schedule_text":
            context.user_data["step"] = "agent_waiting_schedule_text"
            kb = [[MENU_BTN(lang)]]
            if is_kg:
                prompt_text = (
                    "✍️ Напишите режим дня / занятия группы в любом формате.\n\n"
                    "_Например:_\n"
                    "_Понедельник: 9:00 познание, 10:00 творчество_\n"
                    "_Вторник: 9:00 физкультура..._" if lang == "ru"
                    else "✍️ Топтың сабақтарын кез келген форматта жазыңыз."
                )
            else:
                prompt_text = (
                    "✍️ Напишите расписание в любом формате.\n\n"
                    "_Например:_\n"
                    "_Понедельник: 8:00 7А Математика, 9:00 8Б Математика_\n"
                    "_Вторник: 8:00 9В Алгебра..._" if lang == "ru"
                    else "✍️ Кестені кез келген форматта жазыңыз."
                )
            await query.edit_message_text(prompt_text, reply_markup=InlineKeyboardMarkup(kb), parse_mode=ParseMode.MARKDOWN)

        elif data == "agent_schedule_view":
            schedule_json = await self.db.get_schedule(user_id)
            if not schedule_json:
                empty_text = (
                    ("📅 Режим дня не загружен." if is_kg else "📅 Расписание не загружено.") if lang == "ru"
                    else "📅 Кесте жүктелмеген."
                )
                kb = [
                    [InlineKeyboardButton("➕ Загрузить" if lang == "ru" else "➕ Жүктеу", callback_data="agent_schedule")],
                    [MENU_BTN(lang)],
                ]
                await query.edit_message_text(empty_text, reply_markup=InlineKeyboardMarkup(kb))
                return

            schedule = json.loads(schedule_json)
            title = ("📅 *Ваш режим дня:*\n" if is_kg else "📅 *Ваше расписание:*\n") if lang == "ru" \
                else ("📅 *Сіздің күн тәртібіңіз:*\n" if is_kg else "📅 *Сіздің кестеңіз:*\n")
            lines = [title]
            for day, lessons in schedule.items():
                lines.append(f"*{day}:*")
                if isinstance(lessons, list):
                    for l in lessons:
                        if isinstance(l, dict):
                            lines.append("  " + format_lesson(l, lang))
                        else:
                            lines.append(f"  {l}")
                else:
                    lines.append(f"  {lessons}")

            kb = [
                [InlineKeyboardButton("🔄 Обновить" if lang == "ru" else "🔄 Жаңарту", callback_data="agent_schedule")],
                [MENU_BTN(lang)],
            ]
            text = "\n".join(lines)
            if len(text) > 4000:
                text = text[:3900] + "\n_...обрезано_"
            await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(kb), parse_mode=ParseMode.MARKDOWN)

        elif data == "agent_reminders":
            memory = await self.db.get_agent_context(user_id)
            notif_col = user.get("notifications_enabled") if user else 1
            enabled = bool(memory.get("reminders_enabled", True)) and (notif_col is None or bool(notif_col))
            auto_gen = bool(user.get("auto_generate")) if user else False
            title = "🔔 *Напоминания и автогенерация*\n\n" if lang == "ru" else "🔔 *Еске салғыштар мен авто-жасау*\n\n"
            status = ("включены" if enabled else "выключены") if lang == "ru" else ("қосулы" if enabled else "өшірулі")
            ag_status = ("включена" if auto_gen else "выключена") if lang == "ru" else ("қосулы" if auto_gen else "өшірулі")
            is_kg_u = (user or {}).get("role") == "kindergarten"
            desc = (
                f"Напоминания: *{status}*\n"
                f"Автогенерация по расписанию: *{ag_status}*\n\n"
                + ("_Если автогенерация включена, вечером бот напомнит о занятиях на завтра и подготовит к ним документы._" if is_kg_u
                   else "_Если автогенерация включена, вечером бот пришлёт уроки на завтра: вы пишете темы, он делает КСП на каждый урок._")
            ) if lang == "ru" else (
                f"Еске салғыштар: *{status}*\n"
                f"Кесте бойынша авто-жасау: *{ag_status}*\n\n"
                + ("_Авто-жасау қосулы болса, кешке бот ертеңгі іс-әрекеттерді еске салып, оларға құжаттарды дайындайды._" if is_kg_u
                   else "_Авто-жасау қосулы болса, кешке бот ертеңгі сабақтарды жібереді: сіз тақырыптарды жазасыз, ол әр сабаққа ҚМЖ жасайды._")
            )
            kb = [
                [InlineKeyboardButton("🔕 Выключить напоминания" if enabled and lang == "ru" else "🔔 Включить напоминания" if lang == "ru" else ("🔕 Еске салғышты өшіру" if enabled else "🔔 Еске салғышты қосу"), callback_data="agent_reminders_toggle")],
                [InlineKeyboardButton("🤖 " + ("Выключить автогенерацию" if auto_gen and lang == "ru" else "Включить автогенерацию" if lang == "ru" else ("Авто-жасауды өшіру" if auto_gen else "Авто-жасауды қосу")), callback_data="agent_autogen_toggle")],
                [MENU_BTN(lang)]
            ]
            await query.edit_message_text(title + desc, reply_markup=InlineKeyboardMarkup(kb), parse_mode=ParseMode.MARKDOWN)

        elif data == "agent_reminders_toggle":
            memory = await self.db.get_agent_context(user_id)
            notif_col = user.get("notifications_enabled") if user else 1
            cur_enabled = bool(memory.get("reminders_enabled", True)) and (notif_col is None or bool(notif_col))
            new_enabled = not cur_enabled
            await self.db.update_agent_context(user_id, {"reminders_enabled": new_enabled})
            await self.db.set_notifications_enabled(user_id, new_enabled)
            await query.edit_message_text("✅ Настройка напоминаний сохранена." if lang == "ru" else "✅ Еске салғыш параметрі сақталды.", reply_markup=InlineKeyboardMarkup([[MENU_BTN(lang)]]))

        elif data == "agent_autogen_toggle":
            if not user or not user.get("subscribed"):
                await query.edit_message_text(
                    "Автогенерация доступна в платном тарифе. Каждый вечер бот присылает уроки на завтра, вы пишете темы — он делает КСП на каждый урок." if lang == "ru"
                    else "Авто-жасау ақылы тарифте қолжетімді. Бот әр кеш сайын ертеңгі сабақтарды жібереді, сіз тақырыптарды жазасыз — ол әр сабаққа ҚМЖ жасайды.",
                    reply_markup=InlineKeyboardMarkup([
                        [InlineKeyboardButton("⭐ Посмотреть PRO" if lang == "ru" else "⭐ PRO көру", callback_data="prof_sub")],
                        [MENU_BTN(lang)],
                    ])
                )
                return
            new_val = 0 if user.get("auto_generate") else 1
            await self.db.upsert_user(user_id, {"auto_generate": new_val})
            msg = (
                "✅ *Автогенерация включена!*\n\nКаждый вечер (после 15:00) я пришлю уроки на завтра. Ответьте темами — по строке на урок, и я сделаю КСП на каждый." if new_val
                else "❌ *Автогенерация выключена.* Документы будут создаваться только по вашему запросу."
            ) if lang == "ru" else (
                "✅ *Авто-жасау қосылды!*\n\nӘр кеш сайын (после 15:00) ертеңгі сабақтарды жіберемін. Тақырыптарды жазыңыз — әр сабаққа ҚМЖ жасаймын." if new_val
                else "❌ *Авто-жасау өшірілді.*"
            )
            await query.edit_message_text(msg, reply_markup=InlineKeyboardMarkup([[MENU_BTN(lang)]]), parse_mode=ParseMode.MARKDOWN)

        elif data == "agent_reminders_off":
            await self.db.update_agent_context(user_id, {"reminders_enabled": False})
            await self.db.set_notifications_enabled(user_id, False)
            await query.edit_message_text(
                "🔕 Напоминания отключены. Включить их можно в разделе «Напоминания» или командой /on." if lang == "ru"
                else "🔕 Еске салғыштар өшірілді. Оларды «Еске салғыштар» бөлімінен немесе /on командасымен қайта қоса аласыз.",
                reply_markup=InlineKeyboardMarkup([[MENU_BTN(lang)]])
            )

        elif data == "agent_remind_later":
            # Не меняем предпочтение пользователя: лишь переносим следующее уведомление.
            await self.db.update_notified(user_id)
            await query.edit_message_text(
                "Хорошо, напомню позже." if lang == "ru" else "Жақсы, кейінірек еске саламын.",
                reply_markup=InlineKeyboardMarkup([[MENU_BTN(lang)]])
            )

        elif data == "agent_skip":
            await query.edit_message_text(
                "Хорошо, не буду создавать автоматически." if lang == "ru" else "Жақсы, автоматты түрде жасамаймын.",
                reply_markup=InlineKeyboardMarkup([[MENU_BTN(lang)]])
            )

        elif re.fullmatch(r"agent_ksp_\d+", data):
            memory = await self.db.get_agent_context(user_id)
            pend = memory.get("ksp_lessons") or {}
            lessons = pend.get("lessons") or []
            idx = int(data.rsplit("_", 1)[1])
            if idx >= len(lessons):
                await query.answer("Расписание обновилось — откройте его заново" if lang == "ru" else "Кесте жаңарды", show_alert=True)
                return
            await query.answer()
            lesson = lessons[idx]
            context.user_data["step"] = "agent_ksp_topics"
            context.user_data["ksp_pending"] = {"date": pend.get("date", ""), "lessons": [lesson]}
            label = " ".join(p for p in [lesson.get("class") or "", lesson.get("subject") or ""] if p)
            await query.message.reply_text(
                f"✍️ Тема урока «{label}»?" if lang == "ru" else f"✍️ «{label}» сабағының тақырыбы?",
                reply_markup=InlineKeyboardMarkup([[MENU_BTN(lang)]]))

        elif data in {"agent_auto_generate_ksp", "agent_auto_generate_cycle"}:
            from database import can_generate
            from handlers.chat_utils import now_local
            from datetime import timedelta

            if not user or not can_generate(user):
                await query.edit_message_text(
                    "Лимит бесплатных документов исчерпан. Оформите подписку PRO для безлимитной генерации черновиков." if lang == "ru"
                    else "Тегін құжаттар лимиті таусылды. Шексіз құжат жасау үшін PRO тарифін қосыңыз.",
                    reply_markup=InlineKeyboardMarkup([
                        [InlineKeyboardButton("⭐ Посмотреть PRO" if lang == "ru" else "⭐ PRO көру", callback_data="prof_sub")],
                        [MENU_BTN(lang)],
                    ])
                )
                return

            from handlers.documents import DocumentHandler
            doc_type = "lesson_plan" if data == "agent_auto_generate_ksp" else "kindergarten_cycle_schedule"
            schedule_json = await self.db.get_schedule(user_id)
            schedule = json.loads(schedule_json) if schedule_json else {}

            day_names = ["Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье"]
            now_dt = now_local()
            tomorrow_name = day_names[(now_dt + timedelta(days=1)).weekday()]
            today_name = day_names[now_dt.weekday()]

            day_lessons = []
            if isinstance(schedule, dict):
                day_lessons = schedule.get(tomorrow_name) or schedule.get(today_name) or []
                if not day_lessons:
                    for v in schedule.values():
                        if isinstance(v, list) and v:
                            day_lessons = v
                            break
            first_lesson = next((item for item in day_lessons if isinstance(item, dict)), {})

            # Проверяем базу учеников / воспитанников перед генерацией
            students = await self.db.get_students(user_id)

            # _generate использует профиль и полный контекст расписания и базы учеников.
            answers = {}
            if doc_type == "lesson_plan":
                subject = first_lesson.get("subject") or user.get("subject", "")
                class_name = first_lesson.get("class") or user.get("classes", "")
                if subject or class_name:
                    answers["subject_class"] = " ".join(part for part in [subject, class_name] if part)
                if class_name and students:
                    class_students = [s["name"] for s in students if s.get("class_name") == class_name]
                    if class_students:
                        answers["students_list"] = ", ".join(class_students[:25])
            else:
                group_val = (
                    first_lesson.get("class")
                    or user.get("age_group")
                    or user.get("classes")
                    or ("Старшая группа" if lang == "ru" else "Ересек топ")
                )
                topic_val = first_lesson.get("subject") or ("[уточнить]" if lang == "ru" else "[нақтылау]")
                answers = {
                    "organization": user.get("school", ""),
                    "educator_name": user.get("name", ""),
                    "group": group_val,
                    "period": "следующая неделя" if lang == "ru" else "келесі апта",
                    "week_topic": topic_val,
                    "events": "нет" if lang == "ru" else "жоқ",
                }
                if students:
                    pupil_names = [s["name"] for s in students]
                    answers["children_list"] = ", ".join(pupil_names[:25])

            context.user_data.update({
                "doc_type": doc_type,
                "doc_lang": user.get("document_lang") or lang,
                "doc_answers": answers,
                "q_index": 0,
                "step": "waiting_answer",
            })
            await query.edit_message_text("✅ Начинаю генерацию..." if lang == "ru" else "✅ Жасауды бастаймын...")
            await DocumentHandler(self.db, self.api_key)._generate(query.message, context, lang)

        elif data == "agent_suggest_doc":
            doc_type = context.user_data.get("suggested_doc_type")
            if doc_type:
                from handlers.documents import DocumentHandler
                docs = DocumentHandler(self.db, self.api_key)
                context.user_data["doc_type"] = doc_type
                context.user_data["doc_answers"] = context.user_data.get("suggested_doc_data", {})
                context.user_data["q_index"] = 0
                context.user_data["step"] = "waiting_answer"
                await query.edit_message_text(
                    "✅ Начинаю генерацию..." if lang == "ru" else "✅ Жасауды бастаймын..."
                )
                await docs._generate(query.message, context, lang)

    async def _handle_ksp_topics(self, update, context):
        """Ответ учителя с темами завтрашних уроков → КСП на каждый урок полным пайплайном."""
        from handlers.schedule_monitor import parse_topics
        from handlers.documents import DocumentHandler
        from database import can_generate
        message = getattr(update, "effective_message", None) or getattr(update, "message", None)
        user_id = update.effective_user.id
        user = await self.db.get_user(user_id) or {}
        lang = user.get("lang") or "ru"
        pend = context.user_data.pop("ksp_pending", None) or {}
        context.user_data["step"] = None
        lessons = pend.get("lessons") or []
        text = (message.text or "").strip()
        from handlers.schedule_monitor import pending_still_valid
        if not lessons or not pending_still_valid(pend) or text.endswith("?") or text.startswith("/"):
            return False  # это не темы — пусть ответит ассистент
        topics = parse_topics(text, len(lessons))
        jobs = [(l, t) for l, t in zip(lessons, topics) if t]
        if not jobs:
            await message.reply_text("Хорошо, КСП не делаю." if lang == "ru" else "Жарайды, ҚМЖ жасамаймын.")
            return True
        if len(jobs) > 1:
            await message.reply_text((f"✅ Делаю КСП: {len(jobs)} шт. Пришлю по готовности."
                                      if lang == "ru" else f"✅ ҚМЖ жасаймын: {len(jobs)}. Дайын болғанда жіберемін."))
        docs = DocumentHandler(self.db, self.api_key)
        for lesson, topic in jobs:
            user = await self.db.get_user(user_id) or user
            if not can_generate(user):
                await message.reply_text(
                    "Лимит бесплатных документов исчерпан — оформите подписку для безлимита." if lang == "ru"
                    else "Тегін құжаттар лимиті таусылды — шексіз жасау үшін жазылымды қосыңыз.",
                    reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⭐ Тарифы" if lang == "ru" else "⭐ Тарифтер", callback_data="prof_sub")]]))
                break
            subject_class = " ".join(p for p in [lesson.get("subject") or "", lesson.get("class") or ""] if p)
            context.user_data.update({
                "doc_type": "lesson_plan",
                "doc_lang": user.get("document_lang") or lang,
                "doc_answers": {
                    "subject_class": subject_class,
                    "topic": topic,
                    "goals": "автоматически" if lang == "ru" else "автоматты",
                    "date": f"{pend.get('date', '')}, 45 минут".strip(", "),
                },
                "q_index": 0,
                "step": "waiting_answer",
            })
            await docs._generate(message, context, lang)
        return True

    async def handle_photo(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Обрабатывает фото расписания / режима дня"""
        if context.user_data.get("step") != "agent_waiting_schedule_photo":
            return False  # не наш случай

        message = getattr(update, "effective_message", None) or getattr(update, "message", None)
        if not message:
            return False

        user_id = update.effective_user.id
        user    = await self.db.get_user(user_id)
        lang    = user.get("lang", "ru") if user else "ru"
        is_kg   = (user or {}).get("role") == "kindergarten"

        wait_msg = await message.reply_text(
            "🔍 Распознаю..." if lang == "ru" else "🔍 Танылуда..."
        )

        try:
            client = anthropic.AsyncAnthropic(api_key=self.api_key)
            entity = "режима дня / расписания занятий группы детского сада (ОУД)" if is_kg else "расписания уроков учителя"
            base_prompt = f"""Это фото или документ {entity}. Распознай его и верни ТОЛЬКО JSON без markdown:
{{
  "Понедельник": [{{"time": "9:00", "class": "...", "subject": "..."}}],
  "Вторник": [...],
  "Среда": [...],
  "Четверг": [...],
  "Пятница": [...]
}}
Поля урока: "lesson" — номер урока (если указан), "time" — время начала (если не указано — пустая строка "", никогда null), "class", "subject". Не пропускай ни одного урока.
Если не можешь распознать — верни {{"error": "не удалось распознать"}}"""

            if message.photo:
                file_obj = await message.photo[-1].get_file()
                with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tmp:
                    await file_obj.download_to_drive(tmp.name)
                    tmp_path = tmp.name
                with open(tmp_path, "rb") as f:
                    img_data = base64.standard_b64encode(f.read()).decode("utf-8")
                os.unlink(tmp_path)
                messages = [{
                    "role": "user",
                    "content": [
                        {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": img_data}},
                        {"type": "text", "text": base_prompt}
                    ]
                }]
            elif message.document:
                doc = message.document
                fname = (doc.file_name or "file.pdf").lower()
                file_obj = await doc.get_file()
                suffix = ".docx" if fname.endswith(".docx") else ".pdf" if fname.endswith(".pdf") else ".jpg"
                with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
                    await file_obj.download_to_drive(tmp.name)
                    tmp_path = tmp.name

                if fname.endswith(".docx"):
                    import docx
                    d = docx.Document(tmp_path)
                    text_parts = [p.text for p in d.paragraphs if p.text.strip()]
                    for t in d.tables:
                        for row in t.rows:
                            text_parts.append(" | ".join(c.text.strip() for c in row.cells if c.text.strip()))
                    os.unlink(tmp_path)
                    messages = [{"role": "user", "content": f"{base_prompt}\n\nТекст документа:\n" + "\n".join(text_parts)}]
                elif fname.endswith(".pdf"):
                    import pypdf
                    reader = pypdf.PdfReader(tmp_path)
                    text_parts = [page.extract_text() or "" for page in reader.pages]
                    os.unlink(tmp_path)
                    messages = [{"role": "user", "content": f"{base_prompt}\n\nТекст документа:\n" + "\n".join(text_parts)}]
                else:
                    with open(tmp_path, "rb") as f:
                        img_data = base64.standard_b64encode(f.read()).decode("utf-8")
                    os.unlink(tmp_path)
                    media_type = "image/png" if fname.endswith(".png") else "image/jpeg"
                    messages = [{
                        "role": "user",
                        "content": [
                            {"type": "image", "source": {"type": "base64", "media_type": media_type, "data": img_data}},
                            {"type": "text", "text": base_prompt}
                        ]
                    }]
            else:
                return False

            response = await client.messages.create(
                model="claude-haiku-4-5",
                max_tokens=3000,
                messages=messages
            )

            import re
            raw = response.content[0].text.strip() if response.content else "{}"
            raw = re.sub(r"```[a-z]*", "", raw).strip("` \n")
            schedule = json.loads(raw)

            if "error" in schedule:
                raise ValueError(schedule["error"])

            await self.db.save_schedule(user_id, json.dumps(schedule, ensure_ascii=False))
            await self.db.update_agent_context(user_id, {"schedule_loaded": True, "schedule_days": list(schedule.keys())})

            await wait_msg.delete()
            context.user_data["step"] = None

            days_count = len(schedule)
            lessons_count = sum(len(v) if isinstance(v, list) else 1 for v in schedule.values())

            kb = [
                [InlineKeyboardButton("📋 Посмотреть" if lang == "ru" else "📋 Қарау", callback_data="agent_schedule_view")],
                [MENU_BTN(lang)],
            ]
            done_word = "Режим дня загружен!" if is_kg else "Расписание загружено!"
            done_word_kz = "Күн тәртібі жүктелді!" if is_kg else "Кесте жүктелді!"
            await message.reply_text(
                f"✅ *{done_word}*\n\n"
                f"📅 Дней: {days_count}\n"
                f"📚 Занятий: {lessons_count}\n\n"
                f"Теперь бот будет автоматически использовать эти данные при генерации." if lang == "ru" else
                f"✅ *{done_word_kz}*\n\n"
                f"📅 Күн: {days_count}\n"
                f"📚 Сабақ: {lessons_count}",
                reply_markup=InlineKeyboardMarkup(kb),
                parse_mode=ParseMode.MARKDOWN
            )
            return True

        except Exception as e:
            print(f"Schedule parse error: {e}")
            await wait_msg.delete()
            context.user_data["step"] = None
            kb = [
                [InlineKeyboardButton("✍️ Ввести текстом" if lang == "ru" else "✍️ Мәтінмен", callback_data="agent_schedule_text")],
                [MENU_BTN(lang)],
            ]
            await message.reply_text(
                "❌ Не удалось распознать с фото.\n"
                "Попробуйте ввести текстом или сделайте более чёткое фото." if lang == "ru"
                else "❌ Суреттен тану мүмкін болмады.",
                reply_markup=InlineKeyboardMarkup(kb)
            )
            return True

    async def handle_text(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Обрабатывает текстовое расписание / режим дня"""
        if context.user_data.get("step") == "agent_ksp_topics":
            return await self._handle_ksp_topics(update, context)
        if context.user_data.get("step") != "agent_waiting_schedule_text":
            return False

        message = getattr(update, "effective_message", None) or getattr(update, "message", None)
        if not message or not getattr(message, "text", None):
            return
        user_id = update.effective_user.id
        user    = await self.db.get_user(user_id)
        lang    = user.get("lang", "ru") if user else "ru"
        is_kg   = (user or {}).get("role") == "kindergarten"
        text    = message.text.strip()

        wait_msg = await message.reply_text(
            "⏳ Сохраняю..." if lang == "ru" else "⏳ Сақталуда..."
        )

        try:
            client = anthropic.AsyncAnthropic(api_key=self.api_key)
            entity = "режим дня / занятия группы детского сада" if is_kg else "расписание"
            prompt = f"""Пользователь прислал своё {entity} в свободном формате. Преобразуй в JSON:
{{
  "Понедельник": [{{"time": "8:00", "class": "{'старшая группа' if is_kg else '7А'}", "subject": "{'Познание' if is_kg else 'Математика'}"}}, ...],
  "Вторник": [...],
  ...
}}
Поля урока: "lesson" — номер урока (если указан), "time" — время начала (если не указано — пустая строка "", никогда null), "class", "subject". Не пропускай ни одного урока.
Верни ТОЛЬКО JSON без markdown.

ДАННЫЕ:
{text}"""

            response = await client.messages.create(
                model="claude-haiku-4-5",
                max_tokens=3000,
                messages=[{"role": "user", "content": prompt}]
            )

            import re
            raw = response.content[0].text.strip() if response.content else "{}"
            raw = re.sub(r"```[a-z]*", "", raw).strip("` \n")
            schedule = json.loads(raw)

            await self.db.save_schedule(user_id, json.dumps(schedule, ensure_ascii=False))
            await self.db.update_agent_context(user_id, {"schedule_loaded": True})

            await wait_msg.delete()
            context.user_data["step"] = None

            kb = [[InlineKeyboardButton("📋 Посмотреть" if lang == "ru" else "📋 Қарау", callback_data="agent_schedule_view")], [MENU_BTN(lang)]]
            await message.reply_text(
                "✅ *Сохранено!*\n\nТеперь бот использует это автоматически." if lang == "ru"
                else "✅ *Сақталды!*",
                reply_markup=InlineKeyboardMarkup(kb),
                parse_mode=ParseMode.MARKDOWN
            )
            return True

        except Exception as e:
            print(f"Schedule text parse error: {e}")
            await wait_msg.delete()
            context.user_data["step"] = None
            await message.reply_text(
                "❌ Не удалось обработать. Попробуйте другой формат." if lang == "ru"
                else "❌ Өңдеу мүмкін болмады."
            )
            return True

    # ══════════════════════════════════════════════════════
    # УМНЫЕ ПОДСКАЗКИ НА ОСНОВЕ ПАМЯТИ
    # ══════════════════════════════════════════════════════

    async def get_context_for_generation(self, user_id: int) -> str:
        """Собирает сохранённые данные пользователя для точной генерации."""
        user = await self.db.get_user(user_id)
        schedule_json = await self.db.get_schedule(user_id)
        try:
            schedule = json.loads(schedule_json) if schedule_json else {}
            today = datetime.now().strftime("%A")

            day_map = {
                "Monday": "Понедельник", "Tuesday": "Вторник", "Wednesday": "Среда",
                "Thursday": "Четверг", "Friday": "Пятница", "Saturday": "Суббота",
            }
            today_ru = day_map.get(today, "")
            today_lessons = schedule.get(today_ru, []) if isinstance(schedule, dict) else []
            lines = ["КОНТЕКСТ ПОЛЬЗОВАТЕЛЯ ДЛЯ ТОЧНОЙ ГЕНЕРАЦИИ:"]

            if user:
                is_kg = user.get("role") == "kindergarten"
                institution = "детский сад" if is_kg else "школа"
                lines.append(f"Учреждение: {institution}" + (f" ({user.get('school')})" if user.get("school") else ""))
                if is_kg:
                    values = [user.get("age_group"), user.get("position")]
                    if any(values):
                        lines.append("Группа и возраст: " + ", ".join(value for value in values if value))
                else:
                    values = [user.get("subject"), user.get("classes")]
                    if any(values):
                        lines.append("Предмет и классы: " + ", ".join(value for value in values if value))

            documents = await self.db.get_history(user_id, limit=5)
            if documents:
                recent = []
                for document in documents:
                    label = document.get("doc_name") or document.get("doc_type", "документ")
                    date = (document.get("created_at") or "")[:10]
                    recent.append(f"{label} ({date})" if date else label)
                lines.append("Последние документы: " + "; ".join(recent))

            students = await self.db.get_students(user_id)
            if students:
                by_class = {}
                for student in students:
                    by_class.setdefault(student.get("class_name") or "без группы", []).append(student.get("name", ""))
                student_parts = [f"{group}: {', '.join(names[:20])}" for group, names in by_class.items()]
                lines.append("База учеников/детей: " + "; ".join(student_parts))

            if schedule:
                lines.append("РАСПИСАНИЕ / РЕЖИМ ДНЯ:")
            for day, lessons in schedule.items():
                if isinstance(lessons, list):
                    lessons_str = ", ".join(
                        format_lesson(l) for l in lessons if isinstance(l, dict)
                    )
                    lines.append(f"- {day}: {lessons_str}")

            if today_lessons:
                lines.append(f"\nСегодня ({today_ru}):")
                for l in today_lessons:
                    if isinstance(l, dict):
                        lines.append("  • " + format_lesson(l))

            return "\n".join(lines) if len(lines) > 1 else ""
        except Exception:
            return ""
