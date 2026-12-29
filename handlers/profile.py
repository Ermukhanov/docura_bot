import os
import json
import base64
import hashlib
import re
from urllib.parse import quote
import anthropic
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo
from telegram.ext import ContextTypes
from telegram.constants import ParseMode
from telegram.helpers import escape_markdown
from handlers.texts import t
from database import Database, free_limit_for, normalize_class_name
from security import create_auth_token

def _val(user: dict, key: str) -> str:
    """Поле профиля для Markdown: пусто -> «—», спецсимволы экранированы."""
    from telegram.helpers import escape_markdown
    value = str(user.get(key) or "").strip()
    return escape_markdown(value, version=1) if value else "—"


MENU_BTN   = lambda lang: InlineKeyboardButton("🏠 " + ("Главное меню" if lang == "ru" else "Басты мәзір"), callback_data="menu_main")
BACK_BTN   = lambda lang, cb: InlineKeyboardButton("◀️ " + ("Назад" if lang == "ru" else "Артқа"), callback_data=cb)
CANCEL_BTN = lambda lang: InlineKeyboardButton("❌ " + ("Отмена" if lang == "ru" else "Болдырмау"), callback_data="menu_main")


def _md_value(value):
    """Escape user-provided values for the legacy Telegram Markdown mode used here."""
    if value is None:
        value = "—"
    return escape_markdown(str(value), version=1)

KASPI_NUMBER = "+7 771 451 4717"

from pricing import ORG_SEATS, TIER_PRICES, base_tier, tier_days  # noqa: E402
TIER_NAMES  = {"pro": "PRO", "max": "MAX", "b2b": "B2B"}


def students_section_intro(lang, is_kg):
    if is_kg:
        return (
            "👶 *Добро пожаловать в базу воспитанников!*\n\n"
            "Сохраняйте имя ребёнка, возраст, группу и другие известные сведения. "
            "При подготовке документа бот сможет подставить сохранённые данные.\n\n"
            "Добавьте первого воспитанника 👇"
            if lang == "ru" else
            "👶 *Тәрбиеленушілер базасына қош келдіңіз!*\n\n"
            "Баланың атын, жасын, тобын және белгілі деректерді сақтаңыз. "
            "Құжат дайындағанда бот сақталған мәліметтерді қоса алады.\n\n"
            "Бірінші тәрбиеленушіні қосыңыз 👇"
        )
    return (
        "👥 *Добро пожаловать в базу учеников!*\n\n"
        "Здесь вы храните данные своих учеников. Бот сможет подставлять их в документы:\n"
        "✅ При характеристиках — известные оценки и достижения\n"
        "✅ При письмах родителям — имя и сохранённые данные\n\n"
        "Добавьте первого ученика 👇"
        if lang == "ru" else
        "👥 *Оқушылар базасына қош келдіңіз!*\n\n"
        "Мұнда оқушыларыңыздың деректерін сақтайсыз. Бот оларды құжаттарға қоса алады:\n"
        "✅ Мінездемеге — белгілі бағалар мен жетістіктерді\n"
        "✅ Ата-аналарға хатқа — аты мен сақталған деректерді\n\n"
        "Бірінші оқушыны қосыңыз 👇"
    )

def get_site_url() -> str:
    railway_domain = os.getenv("RAILWAY_PUBLIC_DOMAIN") or os.getenv("RAILWAY_STATIC_URL")
    if railway_domain:
        return f"https://{railway_domain.strip('/')}"
    site_url = os.getenv("SITE_URL")
    if site_url:
        return site_url.rstrip("/")
    return "https://docurabot-production.up.railway.app"

class ProfileHandler:
    def __init__(self, db: Database, api_key: str = ""):
        self.db      = db
        # Обработчик создаётся во многих местах без ключа — без этого загрузка списка
        # учеников (текст/фото) всегда падала с ошибкой авторизации ИИ.
        self.api_key = api_key or os.getenv("ANTHROPIC_API_KEY", "")

    async def show(self, query, user_id, lang):
        user = await self.db.get_user(user_id)
        if not user:
            return

        is_kg = user.get("role") == "kindergarten"
        ru = lang == "ru"
        text = await self._profile_text(user, user_id, lang)
        keyboard = [
            [InlineKeyboardButton("✏️ " + ("Изменить данные" if ru else "Деректерді өзгерту"), callback_data="prof_edit")],
            [
                InlineKeyboardButton("⭐ " + ("Тариф" if ru else "Тариф"), callback_data="prof_sub"),
                InlineKeyboardButton("🎁 " + ("Пригласить коллегу" if ru else "Әріптесті шақыру"), callback_data="menu_invite"),
            ],
            [InlineKeyboardButton("⚙️ " + ("Настройки и помощь" if ru else "Баптаулар және көмек"), callback_data="prof_settings")],
            [MENU_BTN(lang)],
        ]
        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.MARKDOWN)

    async def _profile_text(self, user, user_id, lang):
        """Профиль как карточка: имя, место работы, тариф. Пустые поля не показываем строками «—»."""
        from telegram.helpers import escape_markdown
        ru = lang == "ru"
        is_kg = user.get("role") == "kindergarten"
        def v(key):
            value = str(user.get(key) or "").strip()
            return escape_markdown(value, version=1) if value else ""
        name = v("name")
        position = v("position") or (("Воспитатель" if ru else "Тәрбиеші") if is_kg else ("Учитель" if ru else "Мұғалім"))
        school = v("school")
        docs_made = await self.db.count_documents(user_id)
        saved = f"{docs_made * 0.5:g}"
        is_pro = user.get("subscribed", 0)
        tier = (user.get("tier") or ("pro" if is_pro else "free")).lower()
        if is_pro:
            plan = {"max": "Docura MAX", "b2b": ("Docura для организации" if ru else "Мекемеге арналған Docura")}.get(tier, "Docura PRO")
        else:
            total_free = free_limit_for(user)
            left = max(0, total_free - (user.get("free_used", 0) or 0))
            plan = (f"Бесплатный, осталось {left} из {total_free}" if ru else f"тегін, {left}/{total_free} құжат қалды")

        lines = ["*Профиль*" if ru else "*Профиль*", ""]
        lines.append(f"*{name}*" if name else ("_Имя пока не указано_" if ru else "_Аты-жөні әлі көрсетілмеген_"))
        lines.append(", ".join(x for x in (position, school) if x))
        if is_kg:
            details = [
                (("Группа" if ru else "Топ"), v("age_group")),
                (("Заведующая" if ru else "Меңгеруші"), v("director")),
            ]
        else:
            details = [
                (("Предмет" if ru else "Пән"), v("subject")),
                (("Классы" if ru else "Сыныптар"), v("classes")),
                (("Директор" if ru else "Директор"), v("director")),
            ]
        details = [f"{label}: {value}" for label, value in details if value]
        if details:
            lines.append("")
            lines.extend(details)
        lines.append("")
        lines.append(f"{'Тариф' if ru else 'Тариф'}: {plan}")
        if docs_made:
            lines.append(
                f"Документов создано: {docs_made}, это примерно {saved} ч сэкономленного времени" if ru
                else f"Жасалған құжаттар: {docs_made}, шамамен {saved} сағ үнемделді"
            )
        missing = not (user.get("name") and user.get("school"))
        if missing:
            lines.append("")
            lines.append(
                "Заполните имя и место работы, и они будут сами подставляться в документы." if ru
                else "Аты-жөні мен жұмыс орнын толтырыңыз, олар құжаттарға өздігінен қойылады."
            )
        return "\n".join(lines)

    async def show_settings(self, query, user_id, lang):
        user = await self.db.get_user(user_id) or {}
        is_kg = user.get("role") == "kindergarten"
        ru = lang == "ru"
        site_url = get_site_url()
        token = create_auth_token(user_id)
        webapp_url = f"{site_url}/app?tg_id={user_id}&token={token}"
        text = ("*Настройки и помощь*\n\nРежим дня, напоминания, язык бота и связь с нами." if ru
                else "*Баптаулар және көмек*\n\nКүн тәртібі, еске салғыштар, бот тілі және бізбен байланыс.")
        keyboard = [
            [
                InlineKeyboardButton("📅 " + (("Режим дня" if is_kg else "Расписание") if ru else ("Күн тәртібі" if is_kg else "Кесте")), callback_data="agent_schedule"),
                InlineKeyboardButton("🔔 " + ("Напоминания" if ru else "Еске салғыштар"), callback_data="agent_reminders"),
            ],
            [
                InlineKeyboardButton("🌐 " + ("Язык бота" if ru else "Бот тілі"), callback_data="prof_lang"),
                InlineKeyboardButton("📱 " + ("Веб-кабинет" if ru else "Веб-кабинет"), web_app=WebAppInfo(url=webapp_url)),
            ],
            [
                InlineKeyboardButton("❓ " + ("Как пользоваться" if ru else "Қалай қолдану"), callback_data="menu_help"),
                InlineKeyboardButton("✉️ " + ("Написать нам" if ru else "Бізге жазу"), callback_data="prof_complaint"),
            ],
            [BACK_BTN(lang, "menu_profile")],
        ]
        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.MARKDOWN)

    async def callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        query   = update.callback_query
        await query.answer()
        data    = query.data
        user_id = update.effective_user.id
        user    = await self.db.get_user(user_id)
        lang    = user.get("lang", "ru") if user else "ru"
        is_kg   = (user or {}).get("role") == "kindergarten"

        if data == "prof_settings":
            await self.show_settings(query, user_id, lang)
            return

        if data.startswith("student_beh_"):
            # Кнопки выбора поведения (раньше _beh_*: callback не подходил ни под один
            # зарегистрированный паттерн, и нажатие не делало ничего).
            if context.user_data.get("step") != "student_behavior":
                return
            behavior_map = {
                "1": "отличное" if lang == "ru" else "өте жақсы",
                "2": "хорошее" if lang == "ru" else "жақсы",
                "3": "удовлетворительное" if lang == "ru" else "қанағаттанарлық",
            }
            behavior = behavior_map.get(data.rsplit("_", 1)[1], "хорошее" if lang == "ru" else "жақсы")
            context.user_data.setdefault("new_student", {})["behavior"] = behavior
            context.user_data["step"] = "student_parents"
            await query.edit_message_text(("✅ Поведение: " if lang == "ru" else "✅ Мінез-құлқы: ") + behavior)
            await query.message.reply_text(
                "👪 ФИО родителей (или «пропустить»):" if lang == "ru" else "👪 Ата-анасының аты-жөні (немесе «өткізу»):",
                reply_markup=InlineKeyboardMarkup([[CANCEL_BTN(lang)]])
            )
            return

        if data in ("prof_students", "prof_add_student", "prof_upload_students") and (not user or not user.get("subscribed")):
            await query.edit_message_text(
                (("Список детей группы доступен в PRO. Добавьте детей один раз, и их имена будут сами подставляться в характеристики и карты развития."
                  if is_kg else
                  "Список учеников доступен в PRO. Добавьте класс один раз, и имена будут сами подставляться в характеристики.")
                 if lang == "ru" else
                 ("Топ балаларының тізімі PRO тарифінде қолжетімді. Балаларды бір рет қосыңыз, олардың аттары мінездеме мен даму карталарына өздігінен қойылады."
                  if is_kg else
                  "Оқушылар тізімі PRO тарифінде қолжетімді. Сыныпты бір рет қосыңыз, аттар мінездемелерге өздігінен қойылады.")),
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("⭐ Посмотреть PRO" if lang == "ru" else "⭐ PRO көру", callback_data="prof_sub")],
                    [InlineKeyboardButton("Пока не нужно" if lang == "ru" else "Қазір керек емес", callback_data="menu_main")],
                ])
            )
            return

        if data in ("agent_schedule", "agent_reminders"):
            from handlers.agent import AgentHandler
            await AgentHandler(self.db, self.api_key).callback(update, context)
            return

        if data == "prof_edit":
            context.user_data["step"] = "prof_edit_name"
            kb = [[CANCEL_BTN(lang)]]
            await query.edit_message_text(
                ("✏️ *Редактирование профиля*\n\nВведите ваше ФИО:" if lang == "ru"
                 else "✏️ *Профильді өңдеу*\n\nАты-жөніңізді енгізіңіз:"),
                reply_markup=InlineKeyboardMarkup(kb),
                parse_mode=ParseMode.MARKDOWN
            )

        elif data == "prof_complaint":
            context.user_data["step"] = "prof_complaint"
            await query.edit_message_text(
                ("✉️ Напишите жалобу, отзыв или опишите ошибку одним сообщением.\n\nПосле отправки появится кнопка для письма на docurakz@gmail.com."
                 if lang == "ru" else
                 "✉️ Шағымды, пікірді немесе қатені бір хабарламада жазыңыз.\n\nЖібергеннен кейін docurakz@gmail.com поштасына арналған батырма шығады."),
                reply_markup=InlineKeyboardMarkup([[CANCEL_BTN(lang)]])
            )

        elif data == "prof_cabinet":
            site_url = get_site_url()
            token = create_auth_token(user_id)
            browser_url = f"{site_url}/auth?token={token}"
            webapp_url = f"{site_url}/app?tg_id={user_id}&token={token}"
            text = (
                f"💻 *Ваш персональный веб-кабинет Docura*\n"
                f"━━━━━━━━━━━━━━━━━━━━\n"
                f"В веб-панели вам доступны:\n"
                f"• 👥 База {'воспитанников' if is_kg else 'учеников'} с оценками и аналитикой\n"
                f"• 📅 {'Режим дня и сетка занятий ОУД' if is_kg else 'Интерактивное расписание уроков'}\n"
                f"• 📄 Архив и скачивание всех созданных документов\n"
                f"• 📊 Аналитика сэкономленного времени и тарифы\n\n"
                f"🔐 *Безопасный вход:* персональная ссылка с одноразовым ключом доступа:\n`{browser_url}`"
            ) if lang == "ru" else (
                f"💻 *Сіздің Docura жеке веб-кабинетіңіз*\n"
                f"━━━━━━━━━━━━━━━━━━━━\n"
                f"Веб-панельде қолжетімді:\n"
                f"• 👥 {'Тәрбиеленушілер' if is_kg else 'Оқушылар'} базасы\n"
                f"• 📅 {'Күн тәртібі мен ОҮҚ кестесі' if is_kg else 'Интерактивті сабақ кестесі'}\n"
                f"• 📄 Барлық дайын құжаттардың мұрағаты\n"
                f"• 📊 Үнемделген уақыт аналитикасы мен тарифтер\n\n"
                f"🔐 *Қауіпсіз кіру:* бір реттік кіру кілті бар жеке сілтеме:\n`{browser_url}`"
            )
            kb = [
                [
                    InlineKeyboardButton("📱 " + ("Веб-кабинет (Mini App)" if lang == "ru" else "Веб-кабинет (Mini App)"), web_app=WebAppInfo(url=webapp_url)),
                    InlineKeyboardButton("🌐 " + ("В браузере" if lang == "ru" else "Браузерде"), url=browser_url),
                ],
                [BACK_BTN(lang, "menu_profile"), MENU_BTN(lang)],
            ]
            await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(kb), parse_mode=ParseMode.MARKDOWN)
            return

        elif data == "prof_students":
            await self._show_students(query, user_id, lang, is_kg)

        elif data == "prof_sub":
            await self._show_subscription(query, user, lang)

        elif data in ("prof_choose_pro", "prof_choose_pro_promo", "prof_choose_pro_year", "prof_choose_max",
                      "prof_choose_b2b", "prof_choose_b2b_year"):
            tier = data[len("prof_choose_"):]

            if tier == "pro_promo" and user.get("promo_used"):
                await self._show_subscription(query, user, lang)
                return

            context.user_data["chosen_tier"] = tier
            context.user_data["step"] = "waiting_payment_receipt"
            price = f"{TIER_PRICES[tier]:,}".replace(",", " ")
            year = tier_days(tier) > 30

            is_kg_user = user.get("role") == "kindergarten"
            tier_title = {
                "pro": "Docura PRO",
                "pro_promo": "Docura PRO (акция)" if lang == "ru" else "Docura PRO (жеңілдік)",
                "max": "Docura MAX",
                "b2b": ("Docura для детского сада" if is_kg_user else "Docura для школы") if lang == "ru"
                       else ("Балабақшаға арналған Docura" if is_kg_user else "Мектепке арналған Docura"),
            }.get("pro_promo" if tier == "pro_promo" else base_tier(tier), "Docura PRO")

            promo_line_ru = f"\n🔥 Обычная цена {TIER_PRICES['pro']} тг — для вас первый месяц дешевле!\n" if tier == "pro_promo" else ""
            promo_line_kz = f"\n🔥 Әдеттегі бағасы {TIER_PRICES['pro']} ₸, бірінші ай сізге арзанырақ!\n" if tier == "pro_promo" else ""

            text = (
                f"💳 *{tier_title} — {price} ₸ {'за год' if year else 'за месяц'}*\n"
                f"{promo_line_ru}\n"
                f"Переведите *{price} тг* на Kaspi:\n"
                f"`{KASPI_NUMBER}`\n"
                f"_(нажмите чтобы скопировать)_\n\n"
                f"Затем пришлите *скриншот или файл чека* — тариф активируется автоматически ✅\n\n"
                f"_Бот сам проверит сумму и номер получателя_"
            ) if lang == "ru" else (
                f"💳 *{tier_title} — {'жылына' if year else 'айына'} {price} ₸*\n"
                f"{promo_line_kz}\n"
                f"*{price} ₸* осы Kaspi нөміріне аударыңыз:\n"
                f"`{KASPI_NUMBER}`\n\n"
                f"Содан кейін чектің скриншотын немесе файлын жіберіңіз, тариф өздігінен қосылады ✅"
            )
            kb = [[BACK_BTN(lang, "prof_sub")]]
            await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(kb), parse_mode=ParseMode.MARKDOWN)

        elif data == "prof_lang":
            keyboard = [
                [InlineKeyboardButton("🇷🇺 Русский", callback_data="prof_set_lang_ru"),
                 InlineKeyboardButton("🇰🇿 Қазақша", callback_data="prof_set_lang_kz")],
                [MENU_BTN(lang)],
            ]
            text = "🌐 Выберите язык интерфейса:" if lang == "ru" else "🌐 Интерфейс тілін таңдаңыз:"
            await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.MARKDOWN)

        elif data.startswith("prof_set_lang_"):
            new_lang = data.split("_")[-1]
            await self.db.upsert_user(user_id, {"lang": new_lang})
            kb = [[MENU_BTN(new_lang)]]
            await query.edit_message_text(
                "✅ Язык изменён на Русский!" if new_lang == "ru" else "✅ Тіл Қазақшаға өзгертілді!",
                reply_markup=InlineKeyboardMarkup(kb)
            )

        elif data == "prof_add_student":
            context.user_data["step"] = "student_name"
            context.user_data["new_student"] = {}
            kb = [[CANCEL_BTN(lang)]]
            name_q = (
                ("👤 *Добавление воспитанника*\n\nВведите полное имя ребёнка:" if is_kg else
                 "👤 *Добавление ученика*\n\nВведите полное имя ученика:")
                if lang == "ru" else
                ("👤 *Тәрбиеленуші қосу*\n\nБаланың толық атын енгізіңіз:" if is_kg else
                 "👤 *Оқушы қосу*\n\nОқушының толық атын енгізіңіз:")
            )
            await query.edit_message_text(name_q, reply_markup=InlineKeyboardMarkup(kb), parse_mode=ParseMode.MARKDOWN)

        elif data == "prof_upload_students":
            context.user_data["step"] = "student_bulk_upload"
            await query.edit_message_text(
                ("Отправьте список учеников одним сообщением или фото журнала класса.\n\n"
                 "Формат текста:\n1. Иванов Алмаз, 2010, родитель: Иванов А.С.\n2. Петрова Айгерим, 2011\n\n"
                 "Или просто имена через запятую:\nАлмаз Иванов, Айгерим Петрова, Нурлан Ахметов") if lang == "ru" else
                "Оқушылар тізімін бір хабарламамен немесе сынып журналының суретімен жіберіңіз.",
                reply_markup=InlineKeyboardMarkup([[CANCEL_BTN(lang)]])
            )

        elif data == "prof_bulk_confirm":
            pending = context.user_data.pop("bulk_students", [])
            default_class = user.get("age_group") if is_kg else user.get("classes", "")
            # «7А, 8Б» из профиля — это несколько классов, а не класс ученика.
            if default_class and re.search(r"[,;/]", str(default_class)):
                default_class = ""
            for item in pending:
                data = {
                    "name": item["name"], "class_name": item.get("class_name") or default_class or "—",
                    "grades": {}, "achievements": [], "absences": 0,
                    "behavior": "хорошее" if lang == "ru" else "жақсы",
                }
                await self.db.add_student(user_id, data)
                students = await self.db.get_students(user_id)
                saved = next((student for student in reversed(students) if student["name"] == item["name"]), None)
                if saved:
                    await self.db.update_student_for_teacher(saved["id"], user_id, {
                        "birth_date": item.get("birth_date", ""), "parents": item.get("parent_name", ""),
                        "parent_phone": item.get("phone", ""),
                    })
            context.user_data["step"] = None
            await query.edit_message_text(
                (f"✅ Добавлено учеников: {len(pending)}" if lang == "ru" else f"✅ Қосылған оқушылар: {len(pending)}"),
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("👥 " + ("Мои ученики" if not is_kg and lang == "ru" else "Мои воспитанники" if is_kg and lang == "ru" else "Менің оқушыларым"), callback_data="prof_students")], [MENU_BTN(lang)]])
            )

        elif data == "prof_bulk_cancel":
            context.user_data.pop("bulk_students", None)
            context.user_data["step"] = None
            await self._show_students(query, user_id, lang, is_kg)

        elif data.startswith("student_del_"):
            student_id = int(data[12:])
            await self.db.delete_student_for_teacher(student_id, user_id)
            await query.answer("✅ Удалено" if lang == "ru" else "✅ Жойылды", show_alert=False)
            await self._show_students(query, user_id, lang, is_kg)

        elif data.startswith("student_view_"):
            student_id = int(data[13:])
            await self._show_student_detail(query, student_id, user_id, lang, is_kg)

        elif data == "prof_back_students":
            await self._show_students(query, user_id, lang, is_kg)

    async def _show_students(self, query, user_id, lang, is_kg=False):
        students = await self.db.get_students(user_id)
        # Приветствие «Добавьте первого ученика» — только когда база действительно пустая.
        if not students and not await self.db.has_seen_section(user_id, "students"):
            await query.message.reply_text(
                students_section_intro(lang, is_kg), parse_mode=ParseMode.MARKDOWN
            )
            await self.db.mark_section_seen(user_id, "students")
        keyboard = []
        add_btn_text = t(lang, "btn_add_child") if is_kg else t(lang, "btn_add_student")
        t(lang, "no_children") if is_kg else t(lang, "no_students")
        title = ("👥 *Мои воспитанники*" if is_kg else "👥 *Мои ученики*") if lang == "ru" \
            else ("👥 *Менің тәрбиеленушілерім*" if is_kg else "👥 *Менің оқушыларым*")

        if not students:
            keyboard = [
                [InlineKeyboardButton("➕ " + add_btn_text, callback_data="prof_add_student")],
                [InlineKeyboardButton("📋 " + ("Загрузить списком или фото" if lang == "ru" else "Тізім немесе фотомен жүктеу"), callback_data="prof_upload_students")],
                [MENU_BTN(lang)],
            ]
            empty_msg = (
                f"{title}\n"
                f"━━━━━━━━━━━━━━━━━━━━\n\n"
                f"В вашей базе пока нет сохранённых записей.\n\n"
                f"💡 *Зачем нужна база?*\n"
                f"• При составлении характеристик бот сам добавит оценки, успеваемость и достижения каждого ребёнка\n"
                f"• При формировании справок и писем родителям не нужно каждый раз вспоминать данные\n"
                f"• Можно загрузить весь класс одним сообщением или просто сфотографировать журнал!\n\n"
                f"Добавьте своего первого учащегося:"
            ) if lang == "ru" else (
                f"{title}\n"
                f"━━━━━━━━━━━━━━━━━━━━\n\n"
                f"Базада әзірге жазбалар жоқ.\n\n"
                f"💡 *База не үшін қажет?*\n"
                f"• Мінездеме, бақылау талдауы мен даму карталарында балалардың бағалары мен жетістіктері автоматты қойылады\n"
                f"• Ата-аналарға арналған анықтама мен хаттарды тез толтырасыз\n"
                f"• Барлық оқушыларды бір хабарламамен немесе журналды фотоға түсіріп жүктеуге болады!\n\n"
                f"Бірінші баланы қосыңыз:"
            )
            await query.edit_message_text(
                empty_msg,
                reply_markup=InlineKeyboardMarkup(keyboard),
                parse_mode=ParseMode.MARKDOWN
            )
            return

        text = (
            f"{title} ({len(students)})\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"💡 _Данные автоматически используются при генерации характеристик и отчётов._\n\n"
        ) if lang == "ru" else (
            f"{title} ({len(students)})\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"💡 _Деректер мінездемелер мен есептерді құрастыруда автоматты қолданылады._\n\n"
        )
        for s in students:
            grades = json.loads(s.get("grades", "{}"))
            avg = round(sum(grades.values()) / len(grades), 1) if grades else "—"
            if is_kg:
                text += f"👶 {s['name']} • {s['class_name']}\n"
            else:
                text += f"👤 {s['name']} • {s['class_name']} • ср.балл: {avg}\n"

        for s in students:
            keyboard.append([
                InlineKeyboardButton(f"{'👶' if is_kg else '👤'} {s['name']} ({s['class_name']})", callback_data=f"student_view_{s['id']}"),
                InlineKeyboardButton("🗑", callback_data=f"student_del_{s['id']}"),
            ])
        keyboard.append([InlineKeyboardButton("➕ " + add_btn_text, callback_data="prof_add_student")])
        keyboard.append([InlineKeyboardButton("📋 " + ("Загрузить список" if lang == "ru" else "Тізімді жүктеу"), callback_data="prof_upload_students")])
        keyboard.append([MENU_BTN(lang)])

        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.MARKDOWN)

    async def _show_student_detail(self, query, student_id, user_id, lang, is_kg=False):
        s = await self.db.get_student_for_teacher(student_id, user_id)
        if not s:
            return

        grades       = json.loads(s.get("grades", "{}"))
        achievements = json.loads(s.get("achievements", "[]"))
        grades_str   = "\n".join(f"  • {_md_value(k)}: {_md_value(v)}" for k, v in grades.items()) if grades else ("  нет данных" if lang == "ru" else "  деректер жоқ")
        achieve_str  = "\n".join(f"  • {_md_value(a)}" for a in achievements) if achievements else ("  нет" if lang == "ru" else "  жоқ")

        group_label = ("Группа" if lang == "ru" else "Тобы") if is_kg else ("Класс" if lang == "ru" else "Сынып")
        student_name = _md_value(s.get("name"))
        class_name = _md_value(s.get("class_name"))
        behavior = _md_value(s.get("behavior"))
        absences = _md_value(s.get("absences"))
        parents = _md_value(s.get("parents"))
        parent_phone = _md_value(s.get("parent_phone"))
        birth_date = _md_value(s.get("birth_date"))

        text = (
            f"{'👶' if is_kg else '👤'} *{student_name}*\n"
            f"🏷 {group_label}: {class_name}\n"
            f"😊 Поведение: {behavior}\n"
            f"📅 Пропуски: {absences} дн.\n\n"
            f"👪 Родители: {parents}\n"
            f"📞 Телефон: {parent_phone}\n"
            f"🎂 Дата рождения: {birth_date}\n\n"
            f"📊 *{'Достижения' if is_kg else 'Оценки'}:*\n{'' if is_kg else grades_str}\n\n"
            f"🏆 *Достижения:*\n{achieve_str}"
        ) if lang == "ru" else (
            f"{'👶' if is_kg else '👤'} *{student_name}*\n"
            f"🏷 {group_label}: {class_name}\n"
            f"😊 Мінез-құлық: {behavior}\n"
            f"📅 Өткізулер: {absences} күн\n\n"
            f"👪 Ата-ана: {parents}\n"
            f"📞 Телефон: {parent_phone}\n"
            f"🎂 Туған күні: {birth_date}\n\n"
            f"🏆 *Жетістіктер:*\n{achieve_str}"
        )

        keyboard = [
            [BACK_BTN(lang, "prof_back_students")],
            [MENU_BTN(lang)],
        ]
        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.MARKDOWN)

    async def _show_subscription(self, query, user, lang):
        tier  = user.get("tier", "free")
        is_kg = user.get("role") == "kindergarten"
        db_line_ru = "✅ База воспитанников" if is_kg else "✅ База учеников"
        db_line_kz = "✅ Тәрбиеленушілер базасы" if is_kg else "✅ Оқушылар базасы"
        is_sub = bool(user.get("subscribed"))

        total_free = free_limit_for(user)
        free_left = max(0, total_free - user.get("free_used", 0))
        promo_available = not user.get("promo_used") and not is_sub  # иначе цена на кнопке не совпадает со счётом
        pro_price = TIER_PRICES["pro_promo"] if promo_available else TIER_PRICES["pro"]
        max_price = TIER_PRICES["max"]
        b2b_price = TIER_PRICES["b2b"]

        if is_sub and tier in TIER_NAMES:
            cur_tier_name = TIER_NAMES.get(tier, "PRO")
            if lang == "ru":
                text = (
                    f"⭐ *Ваш тариф: Docura {cur_tier_name}*\n\n"
                    f"✅ Безлимитная генерация документов\n"
                    f"✅ Стандарты Министерства просвещения РК\n"
                    f"✅ Голосовой ввод и экспорт в Word (.docx)\n"
                    f"{db_line_ru}\n"
                )
                if tier in ("max", "b2b"):
                    text += (
                        ("✅ Напоминания по режиму дня\n✅ Отчёт для заведующей\n") if is_kg else
                        ("✅ Уроки на завтра по расписанию\n✅ Доклад для завуча из рабочих чатов\n")
                    )
                if tier == "b2b":
                    text += f"✅ 🏢 Доступ для {ORG_SEATS} педагогов\n"
                text += "\nЖелаете сменить тариф или продлить? Выберите вариант ниже:"
            else:
                text = (
                    f"⭐ *Сіздің тарифіңіз: Docura {cur_tier_name}*\n\n"
                    f"✅ Шексіз құжат жасау\n"
                    f"✅ ҚР Оқу-ағарту министрлігінің стандарттары\n"
                    f"✅ Дауыстық енгізу және Word (.docx) экспорт\n"
                    f"{db_line_kz}\n"
                )
                if tier in ("max", "b2b"):
                    text += (
                        ("✅ Күн тәртібі бойынша еске салғыштар\n✅ Меңгерушіге есеп\n") if is_kg else
                        ("✅ Кесте бойынша ертеңгі сабақтар\n✅ Жұмыс чаттарынан оқу ісі меңгерушісіне баяндама\n")
                    )
                if tier == "b2b":
                    text += f"✅ 🏢 {ORG_SEATS} педагогқа қолжетімділік\n"
                text += "\nТарифті жаңартқыңыз келе ме? Төменнен таңдаңыз:"
        else:
            fmt = lambda n: f"{n:,}".replace(",", " ")
            if lang == "ru":
                docs_ru = "циклограммы, планы, карты развития" if is_kg else "КСП, отчёты, характеристики"
                agent_ru = "напоминания по режиму дня и черновики документов заранее" if is_kg else "уроки на завтра и черновики КСП по расписанию"
                boss_ru = "отчёт для заведующей" if is_kg else "доклад для завуча из рабочих чатов"
                text = (
                    f"⭐ *Тарифы Docura*\n\n"
                    f"Бесплатных документов осталось: *{free_left} из {total_free}*\n"
                    f"_Пригласите коллегу и получите +5 документов._\n\n"
                    f"*PRO* — {fmt(pro_price)} ₸ в месяц или {fmt(TIER_PRICES['pro_year'])} ₸ в год\n"
                    f"• Без ограничений: {docs_ru}\n"
                    f"• {db_line_ru.replace('✅ ', '')} и голосовые сообщения\n\n"
                    f"*MAX* — {fmt(max_price)} ₸ в месяц\n"
                    f"• Всё, что в PRO\n"
                    f"• {agent_ru.capitalize()}\n"
                    f"• {boss_ru.capitalize()}\n\n"
                    f"*Для {'детского сада' if is_kg else 'школы'}* — {fmt(b2b_price)} ₸ в месяц или {fmt(TIER_PRICES['b2b_year'])} ₸ в год\n"
                    f"• MAX для {ORG_SEATS} {'воспитателей' if is_kg else 'учителей'}, оплата по счёту\n\n"
                    f"Выберите тариф:"
                )
            else:
                docs_kz = "циклограммалар, жоспарлар, даму карталары" if is_kg else "ҚМЖ, есептер, мінездемелер"
                agent_kz = "күн тәртібі бойынша еске салғыштар және құжат жобаларын алдын ала дайындау" if is_kg else "ертеңгі сабақтар мен кесте бойынша ҚМЖ жобалары"
                boss_kz = "меңгерушіге есеп" if is_kg else "жұмыс чаттарынан оқу ісі меңгерушісіне баяндама"
                text = (
                    f"⭐ *Docura тарифтері*\n\n"
                    f"Тегін құжаттар: *{free_left}/{total_free}* қалды\n"
                    f"_Әріптесіңізді шақырып, +5 құжат алыңыз._\n\n"
                    f"*PRO* — айына {fmt(pro_price)} ₸ немесе жылына {fmt(TIER_PRICES['pro_year'])} ₸\n"
                    f"• Шектеусіз: {docs_kz}\n"
                    f"• {db_line_kz.replace('✅ ', '')} және дауыстық хабарламалар\n\n"
                    f"*MAX* — айына {fmt(max_price)} ₸\n"
                    f"• PRO-дағының бәрі\n"
                    f"• {agent_kz[0].upper() + agent_kz[1:]}\n"
                    f"• {boss_kz[0].upper() + boss_kz[1:]}\n\n"
                    f"*{'Балабақша' if is_kg else 'Мектеп'} үшін* — айына {fmt(b2b_price)} ₸ немесе жылына {fmt(TIER_PRICES['b2b_year'])} ₸\n"
                    f"• {ORG_SEATS} {'тәрбиешіге' if is_kg else 'мұғалімге'} MAX, шот бойынша төлем\n\n"
                    f"Тарифті таңдаңыз:"
                )

        pro_btn_title = (
            f"⭐ PRO — {pro_price} ₸ в месяц" if lang == "ru" else f"⭐ PRO — айына {pro_price} ₸"
        )
        if promo_available and not is_sub:
            pro_btn_title = f"🔥 PRO по акции — {pro_price} ₸" if lang == "ru" else f"🔥 PRO жеңілдікпен — {pro_price} ₸"

        keyboard = [
            [InlineKeyboardButton(pro_btn_title, callback_data="prof_choose_pro_promo" if (promo_available and not is_sub) else "prof_choose_pro")],
            [InlineKeyboardButton((f"📅 PRO на год — {TIER_PRICES['pro_year']:,} ₸" if lang == "ru" else f"📅 PRO бір жылға — {TIER_PRICES['pro_year']:,} ₸").replace(",", " "), callback_data="prof_choose_pro_year")],
            [InlineKeyboardButton(f"🚀 MAX — {max_price:,} ₸".replace(",", " "), callback_data="prof_choose_max")],
            [InlineKeyboardButton((f"🏢 Для {'детского сада' if is_kg else 'школы'} — {b2b_price:,} ₸" if lang == "ru" else f"🏢 {'Балабақша' if is_kg else 'Мектеп'} үшін — {b2b_price:,} ₸").replace(",", " "), callback_data="prof_choose_b2b")],
            [InlineKeyboardButton((f"🏢 {'Детский сад' if is_kg else 'Школа'} на год — {TIER_PRICES['b2b_year']:,} ₸" if lang == "ru" else f"🏢 {'Балабақша' if is_kg else 'Мектеп'} бір жылға — {TIER_PRICES['b2b_year']:,} ₸").replace(",", " "), callback_data="prof_choose_b2b_year")],
            [BACK_BTN(lang, "menu_profile")],
            [MENU_BTN(lang)],
        ]
        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.MARKDOWN)

    async def handle_photo(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if context.user_data.get("step") == "student_bulk_upload":
            await self._parse_students_from_photo(update, context)
            return
        if context.user_data.get("step") == "template_photo":
            from handlers.documents import DocumentHandler
            await DocumentHandler(self.db, self.api_key).handle_photo(update, context)
            return
        await self._process_receipt(update, context, source="photo")

    async def handle_document(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        message = getattr(update, "effective_message", None) or getattr(update, "message", None)
        if not message:
            return
        doc = message.document
        if not doc:
            return
        mime = doc.mime_type or ""
        if not any(x in mime for x in ["image", "pdf", "jpeg", "png"]):
            return
        await self._process_receipt(update, context, source="document")

    async def _process_receipt(self, update: Update, context: ContextTypes.DEFAULT_TYPE, source: str):
        message = getattr(update, "effective_message", None) or getattr(update, "message", None)
        if not message:
            return
        user_id = update.effective_user.id
        user    = await self.db.get_user(user_id)
        lang    = user.get("lang", "ru") if user else "ru"
        tier    = context.user_data.get("chosen_tier", "pro")
        expected_amount = TIER_PRICES.get(tier, 3990)

        wait_msg = await message.reply_text(
            "🔍 Проверяю чек..." if lang == "ru" else "🔍 Чек тексерілуде..."
        )

        try:
            if source == "photo":
                file_obj = await message.photo[-1].get_file()
                media_type = "image/jpeg"
            else:
                file_obj = await message.document.get_file()
                mime = message.document.mime_type or "image/jpeg"
                media_type = mime if "pdf" not in mime else "image/jpeg"

            import tempfile, os
            suffix = ".jpg" if "image" in media_type else ".pdf"
            with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
                await file_obj.download_to_drive(tmp.name)
                tmp_path = tmp.name

            with open(tmp_path, "rb") as f:
                img_data = base64.standard_b64encode(f.read()).decode("utf-8")

            receipt_hash = hashlib.sha256(img_data.encode()).hexdigest()[:16]
            os.unlink(tmp_path)

            used = await self.db.is_receipt_used(receipt_hash)
            if used:
                await wait_msg.delete()
                await message.reply_text(
                    "❌ Этот чек уже был использован для активации." if lang == "ru"
                    else "❌ Бұл чек бұрын қолданылған."
                )
                return

            from handlers.chat_utils import now_local
            today = now_local().strftime("%d.%m.%Y")
            client = anthropic.AsyncAnthropic(api_key=self.api_key)

            prompt = f"""Это чек оплаты Kaspi. Проверь следующее:
1. Получатель содержит номер телефона: {KASPI_NUMBER} (может быть записан без пробелов, с дефисами или скобками — это нормально)
2. Сумма равна {expected_amount} тенге (ровно эта сумма, не другая)
3. Дата операции — сегодня ({today}) или вчера (допустимо)

Ответь ТОЛЬКО в формате JSON без markdown:
{{"valid": true/false, "amount": число_или_null, "reason": "причина если false"}}

Если чек нечёткий или текст плохо читается — valid: false, reason: "нечёткий чек".
Если сумма не совпадает — valid: false, reason: "неверная сумма"."""

            response = await client.messages.create(
                model="claude-sonnet-4-6",
                max_tokens=150,
                messages=[{
                    "role": "user",
                    "content": [
                        {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": img_data}},
                        {"type": "text", "text": prompt}
                    ]
                }]
            )

            import re as re_mod
            raw = response.content[0].text.strip() if response.content else ""
            raw = re_mod.sub(r"```[a-z]*", "", raw).strip("` \n")
            result = json.loads(raw)

        except Exception as e:
            print(f"Receipt check error: {e}")
            await wait_msg.delete()
            await message.reply_text(
                "❌ Не удалось прочитать чек. Пришлите более чёткий скриншот." if lang == "ru"
                else "❌ Чекті оқу мүмкін болмады. Нақтырақ скриншот жіберіңіз."
            )
            return

        await wait_msg.delete()

        amount_ok = result.get("valid") and int(result.get("amount") or 0) == expected_amount

        if not amount_ok:
            reason_map = {
                "ru": {
                    "нечёткий чек": "Чек нечёткий — сделайте более чёткий скриншот.",
                    "неверная сумма": f"Неверная сумма. Нужно ровно {expected_amount} тг.",
                    "другой получатель": f"Получатель не совпадает. Переводите на {KASPI_NUMBER}.",
                    "старый чек": "Чек устарел. Нужна оплата сегодняшним числом.",
                },
                "kz": {
                    "нечёткий чек": "Чек анық емес — нақтырақ скриншот жіберіңіз.",
                    "неверная сумма": f"Сумма дұрыс емес. Дәл {expected_amount} тг керек.",
                    "другой получатель": f"Алушы сәйкес емес. {KASPI_NUMBER} нөміріне аударыңыз.",
                    "старый чек": "Чек ескірген. Бүгінгі күнмен төлем керек.",
                }
            }
            reason = result.get("reason", "неверная сумма")
            msg_map = reason_map.get(lang, reason_map["ru"])
            friendly = next((v for k, v in msg_map.items() if k in reason.lower()), msg_map["неверная сумма"])
            kb = [[InlineKeyboardButton("💳 Выбрать тариф" if lang == "ru" else "💳 Тариф таңдау", callback_data="prof_sub")]]
            await message.reply_text(
                f"❌ Чек не прошёл проверку.\n\n{friendly}" if lang == "ru"
                else f"❌ Чек тексеруден өтпеді.\n\n{friendly}",
                reply_markup=InlineKeyboardMarkup(kb)
            )
            return

        amount = result.get("amount", expected_amount)

        clean_tier = base_tier(tier)
        await self.db.save_receipt_hash(receipt_hash, user_id, clean_tier, amount)
        await self.db.activate_subscription(user_id, tier=clean_tier, expires_in_days=tier_days(tier))
        if tier == "pro_promo":
            await self.db.mark_promo_used(user_id)

        context.user_data.pop("chosen_tier", None)
        context.user_data.pop("step", None)

        tier_title = TIER_NAMES.get(clean_tier, "PRO")
        kb = [[MENU_BTN(lang)]]
        colleagues = ""
        if clean_tier == "b2b":
            colleagues = (f"\n\nЧтобы подключить коллег (до {ORG_SEATS} человек), напишите нам в поддержку: пришлём ссылку." if lang == "ru"
                          else f"\n\nӘріптестеріңізді қосу үшін ({ORG_SEATS} адамға дейін) қолдау қызметіне жазыңыз, сілтеме жібереміз.")
        await message.reply_text(
            f"🎉 *Тариф Docura {tier_title} успешно активирован!*\n\nТеперь у вас расширенный доступ к возможностям платформы. Спасибо за оплату!{colleagues}" if lang == "ru"
            else f"🎉 *Docura {tier_title} тарифі сәтті белсендірілді!*\n\nЕнді платформаның барлық артықшылықтары қолжетімді. Рахмет!{colleagues}",
            reply_markup=InlineKeyboardMarkup(kb),
            parse_mode=ParseMode.MARKDOWN
        )

    async def handle_text(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        message = getattr(update, "effective_message", None) or getattr(update, "message", None)
        if not message or not getattr(message, "text", None):
            return
        user_id = update.effective_user.id
        user    = await self.db.get_user(user_id)
        lang    = user.get("lang", "ru") if user else "ru"
        is_kg   = (user or {}).get("role") == "kindergarten"
        text    = message.text.strip()
        step    = context.user_data.get("step", "")

        cancel_kb = [[CANCEL_BTN(lang)]]

        if step == "prof_complaint":
            context.user_data["step"] = None
            subject = quote("Docura: отзыв или жалоба")
            body = quote(text)
            mail_url = f"mailto:docurakz@gmail.com?subject={subject}&body={body}"
            await message.reply_text(
                "✅ Спасибо! Нажмите кнопку ниже, чтобы отправить сообщение." if lang == "ru" else "✅ Рахмет! Хабарламаны жіберу үшін төмендегі батырманы басыңыз.",
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("✉️ Отправить на почту" if lang == "ru" else "✉️ Поштаға жіберу", url=mail_url)], [MENU_BTN(lang)]])
            )
            return

        if step == "student_bulk_confirm":
            lowered = text.lower()
            if any(w in lowered for w in ["да", "иә", "қосу", "добавить", "ок", "yes", "ага", "жарайды"]):
                pending = context.user_data.pop("bulk_students", [])
                default_class = user.get("age_group") if is_kg else user.get("classes", "")
                # «7А, 8Б» из профиля — это несколько классов, а не класс ученика.
                if default_class and re.search(r"[,;/]", str(default_class)):
                    default_class = ""
            # «7А, 8Б» из профиля — это несколько классов, а не класс ученика.
            if default_class and re.search(r"[,;/]", str(default_class)):
                default_class = ""
                for item in pending:
                    data = {
                        "name": item["name"], "class_name": item.get("class_name") or default_class or "—",
                        "grades": {}, "achievements": [], "absences": 0,
                        "behavior": "хорошее" if lang == "ru" else "жақсы",
                    }
                    await self.db.add_student(user_id, data)
                    students = await self.db.get_students(user_id)
                    saved = next((student for student in reversed(students) if student["name"] == item["name"]), None)
                    if saved:
                        await self.db.update_student_for_teacher(saved["id"], user_id, {
                            "birth_date": item.get("birth_date", ""), "parents": item.get("parent_name", ""),
                            "parent_phone": item.get("phone", ""),
                        })
                context.user_data["step"] = None
                await message.reply_text(
                    (f"✅ Добавлено учеников: {len(pending)}" if lang == "ru" else f"✅ Қосылған оқушылар: {len(pending)}"),
                    reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("👥 " + ("Мои ученики" if not is_kg and lang == "ru" else "Мои воспитанники" if is_kg and lang == "ru" else "Менің оқушыларым"), callback_data="prof_students")], [MENU_BTN(lang)]])
                )
            elif any(w in lowered for w in ["нет", "жоқ", "отмена", "болдырмау", "no"]):
                context.user_data.pop("bulk_students", None)
                context.user_data["step"] = None
                await message.reply_text(
                    "❌ Отменено." if lang == "ru" else "❌ Болдырылмады.",
                    reply_markup=InlineKeyboardMarkup([[MENU_BTN(lang)]])
                )
            else:
                await message.reply_text(
                    "Нажмите кнопку «Добавить всех» или «Отмена» выше." if lang == "ru"
                    else "Жоғарыдағы «Барлығын қосу» немесе «Болдырмау» батырмасын басыңыз."
                )
            return

        if step == "student_bulk_upload":
            await self._parse_students_from_text(update, context, text)
            return

        kg_prof_steps = {
            "prof_edit_name":     ("name",     "prof_edit_school",    ("🏫 Введите название детского сада:" if lang == "ru" else "🏫 Балабақшаның атауын енгізіңіз:")),
            "prof_edit_school":   ("school",   "prof_edit_age_group", ("👶 Введите возрастную группу:\n\n_Пример: старшая группа (5-6 лет)_" if lang == "ru" else "👶 Жас тобын енгізіңіз:")),
            "prof_edit_age_group":("age_group","prof_edit_position",  ("💼 Введите вашу должность:" if lang == "ru" else "💼 Лауазымыңызды енгізіңіз:")),
            "prof_edit_position": ("position", "prof_edit_director",  ("👔 Введите ФИО заведующей:" if lang == "ru" else "👔 Меңгерушінің аты-жөнін енгізіңіз:")),
        }

        teacher_prof_steps = {
            "prof_edit_name":     ("name",     "prof_edit_school",   ("🏫 Введите название школы:" if lang == "ru" else "🏫 Мектептің атауын енгізіңіз:")),
            "prof_edit_school":   ("school",   "prof_edit_subject",  ("📚 Введите ваш предмет:" if lang == "ru" else "📚 Пәніңізді енгізіңіз:")),
            "prof_edit_subject":  ("subject",  "prof_edit_classes",  ("🏷 Введите ваши классы (например: 7А, 8Б):" if lang == "ru" else "🏷 Сыныптарыңызды енгізіңіз:")),
            "prof_edit_classes":  ("classes",  "prof_edit_position", ("💼 Введите вашу должность:" if lang == "ru" else "💼 Лауазымыңызды енгізіңіз:")),
            "prof_edit_position": ("position", "prof_edit_director", ("👔 Введите ФИО директора:" if lang == "ru" else "👔 Директордың аты-жөнін енгізіңіз:")),
        }

        prof_steps = kg_prof_steps if is_kg else teacher_prof_steps

        if step in prof_steps:
            if len(text) < 2:
                await message.reply_text(
                    "❌ Слишком коротко. Попробуйте снова:" if lang == "ru" else "❌ Тым қысқа. Қайталап көріңіз:",
                    reply_markup=InlineKeyboardMarkup(cancel_kb)
                )
                return
            field, next_step, next_q = prof_steps[step]
            await self.db.upsert_user(user_id, {field: text})
            context.user_data["step"] = next_step
            await message.reply_text(next_q, reply_markup=InlineKeyboardMarkup(cancel_kb), parse_mode=ParseMode.MARKDOWN)

        elif step == "prof_edit_director":
            await self.db.upsert_user(user_id, {"director": text})
            context.user_data["step"] = None
            kb = [[MENU_BTN(lang)]]
            await message.reply_text(
                "✅ *Профиль обновлён!*" if lang == "ru" else "✅ *Профиль жаңартылды!*",
                reply_markup=InlineKeyboardMarkup(kb),
                parse_mode=ParseMode.MARKDOWN
            )

        elif step == "student_name":
            if len(text) < 3:
                await message.reply_text(
                    "❌ Введите полное имя (минимум 3 символа):" if lang == "ru" else "❌ Толық атын енгізіңіз:",
                    reply_markup=InlineKeyboardMarkup(cancel_kb)
                )
                return
            context.user_data["new_student"]["name"] = text
            context.user_data["step"] = "student_class"
            group_q = (
                ("🏷 Введите группу (например: старшая «Ромашка»):" if is_kg else "🏷 Введите класс (например: 9А):")
                if lang == "ru" else
                ("🏷 Топты енгізіңіз:" if is_kg else "🏷 Сыныпты енгізіңіз (мысалы: 9А):")
            )
            await message.reply_text(group_q, reply_markup=InlineKeyboardMarkup(cancel_kb))

        elif step == "student_class":
            context.user_data["new_student"]["class_name"] = text
            if is_kg:
                context.user_data["new_student"]["grades"] = {}
                context.user_data["step"] = "student_achievements"
                await message.reply_text(
                    ("🏆 Достижения ребёнка через запятую:\n"
                     "_Например: выступление на утреннике, конкурс рисунков_\n"
                     "Или напишите *пропустить*") if lang == "ru" else
                    ("🏆 Баланың жетістіктерін үтірмен енгізіңіз:\n"
                     "Немесе *өткізу* жазыңыз"),
                    reply_markup=InlineKeyboardMarkup(cancel_kb),
                    parse_mode=ParseMode.MARKDOWN
                )
            else:
                context.user_data["step"] = "student_grades"
                await message.reply_text(
                    ("📊 Введите оценки через запятую:\n"
                     "_Формат: Математика-5, Русский-4_\n"
                     "Или напишите *пропустить*") if lang == "ru" else
                    ("📊 Бағаларды үтірмен енгізіңіз:\n"
                     "_Формат: Математика-5, Орыс тілі-4_\n"
                     "Немесе *өткізу* жазыңыз"),
                    reply_markup=InlineKeyboardMarkup(cancel_kb),
                    parse_mode=ParseMode.MARKDOWN
                )

        elif step == "student_grades":
            grades = {}
            if text.lower() not in ["пропустить", "өткізу", "-", "нет"]:
                # Принимаем «алгебра 5», «алгебра-5», «алгебра: 5», «алгебра — 5»; разделители , ; и перевод строки.
                for part in re.split(r"[,;\n]", text):
                    m = re.match(r"^\s*(.+?)\s*[-–—:=]?\s*([1-5]|10|[6-9])\s*$", part)
                    if m and m.group(1).strip():
                        grades[m.group(1).strip()] = int(m.group(2))
            context.user_data["new_student"]["grades"] = grades
            context.user_data["step"] = "student_achievements"
            await message.reply_text(
                ("🏆 Введите достижения через запятую:\n_Призёр олимпиады, КВН, Волонтёр_\n"
                 "Или напишите *пропустить*") if lang == "ru" else
                ("🏆 Жетістіктерді үтірмен енгізіңіз:\n"
                 "Немесе *өткізу* жазыңыз"),
                reply_markup=InlineKeyboardMarkup(cancel_kb),
                parse_mode=ParseMode.MARKDOWN
            )

        elif step == "student_achievements":
            achievements = []
            if text.lower() not in ["пропустить", "өткізу", "-", "нет", "жоқ"]:
                achievements = [a.strip() for a in text.split(",") if a.strip()]
            context.user_data["new_student"]["achievements"] = achievements
            context.user_data["step"] = "student_absences"
            await message.reply_text(
                "📅 Количество пропущенных дней (введите число или 0):" if lang == "ru"
                else "📅 Өткізген күндер санын енгізіңіз (0 немесе сан):",
                reply_markup=InlineKeyboardMarkup(cancel_kb)
            )

        elif step == "student_absences":
            try:
                absences = int(text)
            except Exception:
                absences = None
            if absences is None or absences < 0:
                await message.reply_text(
                    "Введите целое неотрицательное число (или 0)." if lang == "ru"
                    else "0 немесе одан үлкен бүтін сан енгізіңіз."
                )
                return
            context.user_data["new_student"]["absences"] = absences
            context.user_data["step"] = "student_behavior"
            kb = [
                [InlineKeyboardButton("😊 " + ("Отличное" if lang == "ru" else "Өте жақсы"), callback_data="student_beh_1"),
                 InlineKeyboardButton("🙂 " + ("Хорошее" if lang == "ru" else "Жақсы"),      callback_data="student_beh_2")],
                [InlineKeyboardButton("😐 " + ("Удовл." if lang == "ru" else "Қанағат."),    callback_data="student_beh_3")],
                [CANCEL_BTN(lang)],
            ]
            beh_q = (
                ("😊 Выберите поведение ребёнка:" if is_kg else "😊 Выберите поведение ученика:")
                if lang == "ru" else
                ("😊 Баланың мінез-құлқын таңдаңыз:" if is_kg else "😊 Оқушының мінез-құлқын таңдаңыз:")
            )
            await message.reply_text(beh_q, reply_markup=InlineKeyboardMarkup(kb))

        elif step == "student_behavior":
            behavior_map = {
                "1": "отличное" if lang == "ru" else "өте жақсы",
                "2": "хорошее"  if lang == "ru" else "жақсы",
                "3": "удовлетворительное" if lang == "ru" else "қанағаттанарлық",
            }
            behavior = behavior_map.get(text, text)
            context.user_data["new_student"]["behavior"] = behavior
            context.user_data["step"] = "student_parents"
            await message.reply_text(
                "👪 ФИО родителей (или «пропустить»):" if lang == "ru" else "👪 Ата-анасының аты-жөні (немесе «өткізу»):",
                reply_markup=InlineKeyboardMarkup(cancel_kb)
            )

        elif step == "student_parents":
            context.user_data["new_student"]["parents"] = "" if text.lower() in {"пропустить", "өткізу", "-", "нет", "жоқ"} else text
            context.user_data["step"] = "student_parent_phone"
            await message.reply_text(
                "📞 Телефон родителей (или «пропустить»):" if lang == "ru" else "📞 Ата-анасының телефоны (немесе «өткізу»):",
                reply_markup=InlineKeyboardMarkup(cancel_kb)
            )

        elif step == "student_parent_phone":
            context.user_data["new_student"]["parent_phone"] = "" if text.lower() in {"пропустить", "өткізу", "-", "нет", "жоқ"} else text
            context.user_data["step"] = "student_birth_date"
            await message.reply_text(
                "🎂 Дата рождения (или «пропустить»):" if lang == "ru" else "🎂 Туған күні (немесе «өткізу»):",
                reply_markup=InlineKeyboardMarkup(cancel_kb)
            )

        elif step == "student_birth_date":
            context.user_data["new_student"]["birth_date"] = "" if text.lower() in {"пропустить", "өткізу", "-", "нет", "жоқ"} else text
            await self._finish_add_student(update, context, user_id, lang, is_kg)

    async def _finish_add_student(self, update, context, user_id, lang, is_kg=False):
        message = getattr(update, "effective_message", None) or getattr(update, "message", None)
        student_data = context.user_data.pop("new_student", {})
        if not student_data.get("behavior"):
            student_data["behavior"] = "хорошее" if lang == "ru" else "жақсы"
        await self.db.add_student(user_id, student_data)
        saved = next((s for s in reversed(await self.db.get_students(user_id)) if s["name"] == student_data.get("name")), None)
        if saved:
            await self.db.update_student_for_teacher(saved["id"], user_id, {
                "parents": student_data.get("parents", ""),
                "parent_phone": student_data.get("parent_phone", ""),
                "birth_date": student_data.get("birth_date", ""),
            })
        context.user_data["step"] = None
        name = student_data.get("name", "")
        list_btn_text = t(lang, "btn_my_children") if is_kg else t(lang, "btn_my_students")
        kb = [
            [InlineKeyboardButton("➕ " + ("Добавить ещё" if lang == "ru" else "Тағы қосу"), callback_data="prof_add_student")],
            [InlineKeyboardButton("👥 " + list_btn_text,  callback_data="prof_students")],
            [MENU_BTN(lang)],
        ]
        if message:
            await message.reply_text(
                f"✅ *{name}* добавлен в базу!" if lang == "ru" else f"✅ *{name}* базаға қосылды!",
                reply_markup=InlineKeyboardMarkup(kb),
                parse_mode=ParseMode.MARKDOWN
            )

    async def _parse_students_from_text(self, update, context, raw_text: str):
        await self._parse_students_with_ai(update, context, [{"type": "text", "text": raw_text}])

    async def _parse_students_from_photo(self, update, context):
        message = getattr(update, "effective_message", None) or getattr(update, "message", None)
        if not message or not getattr(message, "photo", None):
            return
        user = await self.db.get_user(update.effective_user.id)
        lang = user.get("lang", "ru") if user else "ru"
        wait = await message.reply_text("🔍 Читаю список..." if lang == "ru" else "🔍 Тізім оқылуда...")
        try:
            photo = message.photo[-1]
            file_obj = await photo.get_file()
            import tempfile, os
            with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tmp:
                await file_obj.download_to_drive(tmp.name)
                path = tmp.name
            with open(path, "rb") as file:
                encoded = base64.standard_b64encode(file.read()).decode("utf-8")
            os.unlink(path)
            await wait.delete()
            await self._parse_students_with_ai(update, context, [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": encoded}}])
        except Exception:
            await wait.delete()
            await message.reply_text("Не удалось прочитать фото. Пришлите более чёткое изображение." if lang == "ru" else "Фотоны оқу мүмкін болмады. Анығырақ сурет жіберіңіз.")

    async def _parse_students_with_ai(self, update, context, content: list):
        message = getattr(update, "effective_message", None) or getattr(update, "message", None)
        if not message:
            return
        user = await self.db.get_user(update.effective_user.id)
        lang = user.get("lang", "ru") if user else "ru"
        prompt = ("Извлеки список учеников из текста или изображения. Верни ТОЛЬКО JSON-массив: "
                  "[{\"name\":\"\", \"class_name\":\"\", \"birth_date\":\"\", \"parent_name\":\"\", \"phone\":\"\"}]. "
                  "class_name — класс/группа, если указан (в т.ч. в заголовке списка — тогда он у всех). "
                  "birth_date — дата или год рождения. "
                  "Если данных нет — оставь поле пустым. Не придумывай данные.")
        try:
            client = anthropic.AsyncAnthropic(api_key=self.api_key)
            response = await client.messages.create(model="claude-haiku-4-5", max_tokens=4000,
                                              messages=[{"role": "user", "content": content + [{"type": "text", "text": prompt}]}])
            raw_text = response.content[0].text.strip() if response.content else ""
            raw = re.sub(r"```[a-z]*", "", raw_text).strip("` \n")
            match = re.search(r"\[.*\]", raw, re.DOTALL)
            parsed = json.loads(match.group(0) if match else raw)
            students = [item for item in parsed if isinstance(item, dict) and str(item.get("name", "")).strip()]
        except Exception as exc:
            print(f"Student list parse error: {exc}")
            students = []
        if not students:
            await message.reply_text("Не удалось найти учеников. Попробуйте другой текст или более чёткое фото." if lang == "ru" else "Оқушылар тізімі табылмады. Басқа мәтін не анығырақ фото жіберіңіз.")
            return
        context.user_data["bulk_students"] = students
        context.user_data["step"] = "student_bulk_confirm"
        names = "\n".join(
            f"• {item['name']}" + (f" — {normalize_class_name(item['class_name'])}" if item.get("class_name") else "")
            for item in students[:30])
        await message.reply_text(
            (f"Нашёл {len(students)} учеников. Добавить всех?\n\n{names}" if lang == "ru" else f"{len(students)} оқушы табылды. Барлығын қосу керек пе?\n\n{names}"),
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Добавить всех" if lang == "ru" else "Барлығын қосу", callback_data="prof_bulk_confirm")], [InlineKeyboardButton("Отмена" if lang == "ru" else "Болдырмау", callback_data="prof_bulk_cancel")]])
        )
