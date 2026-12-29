from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes
from telegram.constants import ParseMode
from telegram.error import BadRequest
import asyncio
import logging
from database import Database
from pricing import ORG_SEATS
from handlers.documents import DOC_NAMES, CAT_DOCS_ALL
import os

logger = logging.getLogger(__name__)

# Доступ к админке — по Telegram ID (переменная окружения ADMIN_IDS, через запятую).
# Раньше вход был по логину/паролю, а флаг admin_auth хранился в user_data —
# он стирался при любом context.user_data.clear() (создание документа, /cancel,
# /new, онбординг) и при каждом перезапуске бота, после чего ВСЕ кнопки админки
# отвечали «Нет доступа». Telegram ID подделать нельзя, а хранить его не надо.
def _parse_admin_ids():
    raw = os.getenv("ADMIN_IDS", "6561112046")
    ids = set()
    for part in raw.replace(";", ",").split(","):
        part = part.strip()
        if part.lstrip("-").isdigit():
            ids.add(int(part))
    return ids

ADMIN_IDS = _parse_admin_ids()


INVITE_TEXT = {
    "ru": "🎄 Здравствуйте! Скоро Новый год. Docura за минуту сделает сценарий утренника, КСП, циклограмму или характеристику. Нажмите кнопку ниже и ответьте на 3 вопроса, первые 3 документа бесплатно.",
    "kz": "🎄 Сәлеметсіз бе! Жаңа жыл жақындап қалды. Docura 1 минутта мереке сценарийін, ҚМЖ, циклограмма немесе мінездеме жасап береді. Төмендегі түймені басып, 3 сұраққа жауап беріңіз, алғашқы 3 құжат тегін.",
}


def is_admin(user_id) -> bool:
    return user_id in ADMIN_IDS


def _esc(text) -> str:
    """Экранирование для Telegram Markdown (v1): имена, школы и названия
    документов с символами _ * ` [ ломали разбор и кнопка «молча» не работала."""
    text = "" if text is None else str(text)
    for ch in ("\\", "_", "*", "`", "["):
        text = text.replace(ch, "\\" + ch)
    return text


def _funnel_step_label(step):
    if not step:
        return "не зафиксирован"
    labels = {
        "doc_generated": "документ создан",
        "registration_confirmation": "подтверждение анкеты",
        "first_document_role_choice": "выбор школы или детского сада",
        "first_document_language_choice": "выбор языка первого документа",
        "document_language_choice": "выбор языка документа",
        "document_monitoring_observations": "ввод наблюдений для мониторинга",
    }
    if step in labels:
        return labels[step]
    if step.startswith("registration_question_"):
        return f"анкета, вопрос {step.rsplit('_', 1)[-1]}"
    if step.startswith("onboarding_step_"):
        return f"онбординг, шаг {step.rsplit('_', 1)[-1]}"
    if step.startswith("document_") and "_question_" in step:
        document, question = step[len("document_"):].split("_question_", 1)
        doc_name = DOC_NAMES.get("ru", {}).get(document, document)
        return f"{doc_name}, вопрос {question.replace('_of_', ' из ')}"
    return str(step)


async def _safe_edit(query, text, **kwargs):
    """edit_message_text, который не падает на типичных ошибках Telegram:
    «message is not modified» (повторное нажатие) и ошибке разбора Markdown."""
    try:
        return await query.edit_message_text(text, **kwargs)
    except BadRequest as e:
        msg = str(e).lower()
        if "message is not modified" in msg:
            return None
        if "parse entities" in msg or "find end of the entity" in msg:
            kwargs.pop("parse_mode", None)
            try:
                return await query.edit_message_text(text, **kwargs)
            except BadRequest as e2:
                if "message is not modified" in str(e2).lower():
                    return None
                raise
        raise


ALL_DOC_TYPES = []
for cat_list in CAT_DOCS_ALL.values():
    for d in cat_list:
        if d not in ALL_DOC_TYPES:
            ALL_DOC_TYPES.append(d)


class AdminHandler:
    def __init__(self, db: Database):
        self.db = db

    async def login(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """/mernar — открывает админ-меню, если ID в ADMIN_IDS."""
        message = getattr(update, "effective_message", None) or getattr(update, "message", None)
        if not message:
            return
        if not is_admin(update.effective_user.id):
            await message.reply_text("⛔ Нет доступа.")
            return
        context.user_data["step"] = "admin_panel"
        await self._send_menu(message.chat_id, context)

    async def callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        query = update.callback_query
        data  = query.data
        answered = False

        async def answer_once(*args, **kwargs):
            nonlocal answered
            if answered:
                return None
            answered = True
            return await query.answer(*args, **kwargs)

        TIER_NAMES = {"pro": "PRO", "max": "MAX", "b2b": "B2B"}

        if not is_admin(update.effective_user.id):
            await answer_once("⛔ Нет доступа", show_alert=True)
            return
        await answer_once()

        if data.startswith("admin_activate_") and data != "admin_activate_btn" and data != "admin_activate_max_btn":
            rest = data[len("admin_activate_"):]
            try:
                if rest.startswith("id_"):
                    tier = "pro"
                    tg_id = int(rest[3:])
                else:
                    tier_part, _, tg_id_part = rest.partition("_")
                    tier = tier_part if tier_part in TIER_NAMES else "pro"
                    tg_id = int(tg_id_part) if tg_id_part else int(rest)
            except ValueError:
                await answer_once("❌ Некорректный ID", show_alert=True)
                return

            await self.db.activate_subscription(tg_id, tier=tier)
            t_name = TIER_NAMES.get(tier, "PRO")
            note = f"\n\n✅ {t_name.upper()} АКТИВИРОВАН"
            try:
                caption = getattr(query.message, "caption", None)
                if caption is not None:
                    await query.edit_message_caption(caption=caption + note)
                else:
                    msg_text = getattr(query.message, "text", "") or ""
                    await _safe_edit(query, msg_text + note)
            except BadRequest as e:
                logger.warning("admin activate: cannot annotate message: %s", e)
            try:
                extra_perks = "\n💎 Включает автоматизацию расписания и сводные отчёты." if tier == "max" else ""
                await context.bot.send_message(
                    chat_id=tg_id,
                    text=f"🎉 *Поздравляем! Подписка {t_name} активирована.*\n\nТеперь у вас безлимитный доступ к документам!{extra_perks}",
                    parse_mode=ParseMode.MARKDOWN
                )
            except Exception:
                pass
            return

        if data == "admin_stats":
            await self._show_stats(query)
        elif data == "admin_users":
            await self._show_users(query, filt="all")
        elif data == "admin_users_pro":
            await self._show_users(query, filt="pro")
        elif data == "admin_users_max":
            await self._show_users(query, filt="max")
        elif data == "admin_users_free":
            await self._show_users(query, filt="free")
        elif data == "admin_users_kg":
            await self._show_users(query, filt="kg")
        elif data == "admin_users_unregistered":
            await self._show_users(query, filt="unregistered")
        elif data.startswith("admin_user_"):
            await self._show_user_detail(query, int(data[len("admin_user_"):]))
        elif data.startswith("admin_doc_"):
            await self._show_document(query, int(data[len("admin_doc_"):]))
        elif data == "admin_broadcast_unregistered":
            users = await self.db.get_unregistered_users()
            ru_count = sum(1 for user in users if user.get("lang") == "ru")
            kz_count = len(users) - ru_count
            context.user_data["step"] = None
            text = (
                f"📨 *Приглашение незарегистрированным*\n\n"
                f"Получателей: *{len(users)}* (русский: {ru_count}, қазақша: {kz_count})\n\n"
                f"🇷🇺 {INVITE_TEXT['ru']}\n\n🇰🇿 {INVITE_TEXT['kz']}\n\n"
                "Под сообщением кнопки: новогодний сценарий, КСП, циклограмма, характеристика."
            )
            kb = [[InlineKeyboardButton("✅ Отправить", callback_data="admin_broadcast_unregistered_confirm")],
                  [InlineKeyboardButton("← Назад", callback_data="admin_menu")]]
            await _safe_edit(query, text, reply_markup=InlineKeyboardMarkup(kb), parse_mode=ParseMode.MARKDOWN)
        elif data in {"admin_funnel", "admin_funnel_all"}:
            await self._show_funnel(query, None if data == "admin_funnel_all" else 30)
        elif data == "admin_winback":
            users = await self.db.get_winback_candidates()
            text = (
                f"💬 *Спросить ушедших*\n\n"
                f"Кому: *{len(users)}* — пришли больше суток назад и не создали ни одного документа "
                f"(каждому — один раз).\n\n"
                "Сообщение: «Вы заходили, но не создали документ. Что помешало? За ответ +2 бесплатных документа» "
                "и кнопки с причинами + «напишу своими словами».\n\n"
                "Ответы придут вам сюда и появятся в «Воронке»."
            )
            kb = [[InlineKeyboardButton(f"✅ Отправить ({len(users)})", callback_data="admin_winback_confirm")] if users else [],
                  [InlineKeyboardButton("← Назад", callback_data="admin_menu")]]
            await _safe_edit(query, text, reply_markup=InlineKeyboardMarkup([r for r in kb if r]), parse_mode=ParseMode.MARKDOWN)
        elif data == "admin_winback_confirm":
            from handlers.feedback import send_winback
            await query.edit_message_reply_markup(reply_markup=None)
            sent, failed = await send_winback(context.bot, self.db)
            await _safe_edit(query, f"💬 Опрос отправлен: {sent}; не доставлено (заблокировали бота): {failed}.",
                             reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("← Админ-панель", callback_data="admin_menu")]]))
        elif data == "admin_broadcast_unregistered_confirm":
            users = await self.db.get_unregistered_users()
            await query.edit_message_reply_markup(reply_markup=None)
            sent = failed = 0
            for user in users:
                lang = user.get("lang")
                lang = "ru" if lang == "ru" else "kz"
                from handlers.onboarding import OnboardingHandler
                try:
                    await context.bot.send_message(
                        chat_id=user["tg_id"], text=INVITE_TEXT[lang],
                        reply_markup=OnboardingHandler(self.db)._first_screen_keyboard(lang),
                    )
                    sent += 1
                except Exception:
                    failed += 1
                await asyncio.sleep(0.05)
            await _safe_edit(query, f"📨 Рассылка завершена. Доставлено: {sent}; не доставлено: {failed}.",
                             reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("← Админ-панель", callback_data="admin_menu")]]))
        elif data.startswith("admin_users_page_"):
            _, _, _, filt, page = data.split("_", 4)
            if filt in {"all", "pro", "max", "free", "kg", "unregistered"} and page.isdigit():
                await self._show_users(query, filt=filt, page=int(page))
        elif data == "admin_docs":
            await self._show_recent_docs(query)
        elif data == "admin_broadcast":
            context.user_data["step"] = "admin_broadcast"
            kb = [[InlineKeyboardButton("← Назад", callback_data="admin_menu")]]
            await _safe_edit(query, "📢 Введите текст рассылки:", reply_markup=InlineKeyboardMarkup(kb))
        elif data == "admin_orgs":
            await self._show_orgs(query, context)
            return

        elif data == "admin_org_new":
            context.user_data["step"] = "admin_org_create"
            await query.message.reply_text(
                "🏢 Напишите название и число мест через запятую.\nПример: Садик Балапан, 10")
            return

        elif data.startswith("admin_org_off_") or data.startswith("admin_org_on_"):
            on = data.startswith("admin_org_on_")
            code = data.split("_", 3)[3]
            n = await self.db.set_org_active(code, on)
            await query.message.reply_text(("✅ Включено" if on else "⏸ Выключено") + f": педагогов затронуто — {n}")
            await self._show_orgs(query, context)
            return

        elif data == "admin_activate_btn":
            context.user_data["step"] = "admin_activate"
            kb = [[InlineKeyboardButton("← Назад", callback_data="admin_menu")]]
            await _safe_edit(query, "💳 Введите Telegram ID для активации PRO:", reply_markup=InlineKeyboardMarkup(kb))
        elif data == "admin_activate_max_btn":
            context.user_data["step"] = "admin_activate_max"
            kb = [[InlineKeyboardButton("← Назад", callback_data="admin_menu")]]
            await _safe_edit(query, "💎 Введите Telegram ID для активации MAX:", reply_markup=InlineKeyboardMarkup(kb))
        elif data == "admin_deactivate_btn":
            context.user_data["step"] = "admin_deactivate"
            kb = [[InlineKeyboardButton("← Назад", callback_data="admin_menu")]]
            await _safe_edit(query, "🔓 Введите Telegram ID для отмены PRO:", reply_markup=InlineKeyboardMarkup(kb))
        elif data == "admin_reset_btn":
            context.user_data["step"] = "admin_reset"
            kb = [[InlineKeyboardButton("← Назад", callback_data="admin_menu")]]
            await _safe_edit(query, 
                "♻️ Введите Telegram ID пользователя для сброса аккаунта:",
                reply_markup=InlineKeyboardMarkup(kb)
            )
        elif data.startswith("admin_reset_confirm_"):
            tg_id = int(data[len("admin_reset_confirm_"):])
            if await self.db.reset_user_account(tg_id):
                target_data = context.application.user_data.get(tg_id)
                if target_data is not None:
                    target_data.clear()
                context.user_data["step"] = "admin_panel"
                await _safe_edit(query, 
                    "✅ Аккаунт пользователя сброшен. Пользователь не удален и не заблокирован",
                    reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("← Главное меню", callback_data="admin_menu")]])
                )
            else:
                await _safe_edit(query, 
                    "❌ Пользователь с таким Telegram ID не найден.",
                    reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("← Главное меню", callback_data="admin_menu")]])
                )
        elif data == "admin_reset_cancel":
            context.user_data["step"] = "admin_panel"
            await self._show_menu(query)
        elif data == "admin_menu":
            await self._show_menu(query)

        elif data == "admin_samples":
            await self._show_samples_menu(query)
        elif data == "admin_samples_add":
            await self._show_doc_type_picker(query, page=0)
        elif data.startswith("admin_samples_page_"):
            page = int(data.split("_")[-1])
            await self._show_doc_type_picker(query, page=page)
        elif data.startswith("admin_samples_pick_"):
            doc_type = data[len("admin_samples_pick_"):]
            context.user_data["sample_doc_type"] = doc_type
            context.user_data["step"] = "admin_sample_lang"
            kb = [
                [InlineKeyboardButton("🇷🇺 Русский", callback_data="admin_sample_lang_ru"),
                 InlineKeyboardButton("🇰🇿 Қазақша", callback_data="admin_sample_lang_kz")],
                [InlineKeyboardButton("← Назад", callback_data="admin_samples_add")],
            ]
            name = DOC_NAMES.get("ru", {}).get(doc_type, doc_type)
            await _safe_edit(query, 
                f"📄 Тип документа: *{name}*\n\nНа каком языке образец?",
                reply_markup=InlineKeyboardMarkup(kb),
                parse_mode=ParseMode.MARKDOWN
            )
        elif data.startswith("admin_sample_lang_"):
            doc_lang = data.split("_")[-1]
            context.user_data["sample_lang"] = doc_lang
            context.user_data["step"] = "admin_sample_text"
            kb = [[InlineKeyboardButton("← Назад", callback_data="admin_samples_add")]]
            await _safe_edit(query, 
                "✍️ Отправьте текст образца документа.\n\n"
                "Скопируйте готовый, реальный, качественный документ — бот будет ориентироваться "
                "на его структуру и стиль при генерации этого типа документов.",
                reply_markup=InlineKeyboardMarkup(kb)
            )
        elif data == "admin_samples_list":
            await self._show_samples_list(query)
        elif data.startswith("admin_sample_del_"):
            sample_id = int(data.split("_")[-1])
            await self.db.delete_sample(sample_id)
            await self._show_samples_list(query)
        elif data.startswith("admin_sample_toggle_"):
            sample_id = int(data.split("_")[-1])
            await self.db.toggle_sample(sample_id)
            await self._show_samples_list(query)

    async def handle_text(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        message = getattr(update, "effective_message", None) or getattr(update, "message", None)
        if not message or not getattr(message, "text", None):
            return
        step  = context.user_data.get("step", "")
        text  = message.text.strip()

        if not is_admin(update.effective_user.id):
            context.user_data["step"] = None
            await message.reply_text("⛔ Нет доступа.")
            return

        if step == "admin_panel":
            await self._send_menu(message.chat_id, context)

        elif step == "admin_org_create":
            name, _, seats = text.rpartition(",")
            if not name.strip():
                name, seats = text, str(ORG_SEATS)
            try:
                seats_n = int(seats.strip())
            except ValueError:
                seats_n = ORG_SEATS
            code = await self.db.create_org(name, seats_n)
            bot_name = (await context.bot.get_me()).username
            link = f"https://t.me/{bot_name}?start=org_{code}"
            await message.reply_text(
                f"✅ Организация «{name.strip()}» создана, мест: {seats_n}.\n\n"
                f"Ссылка для педагогов (руководитель отправляет её в общий чат):\n{link}\n\n"
                f"Каждый, кто перейдёт по ссылке, сразу получает безлимит.",
                disable_web_page_preview=True,
            )
            context.user_data["step"] = "admin_panel"
            await self._send_menu(message.chat_id, context)

        elif step == "admin_activate":
            try:
                tg_id = int(text.strip())
                await self.db.activate_subscription(tg_id, tier="pro")
                await message.reply_text(f"✅ Подписка PRO активирована для {tg_id}")
                try:
                    await context.bot.send_message(
                        chat_id=tg_id,
                        text="🎉 *Поздравляем! Подписка PRO активирована.*\n\nТеперь у вас безлимитный доступ к документам!",
                        parse_mode=ParseMode.MARKDOWN
                    )
                except Exception:
                    pass
            except Exception:
                await message.reply_text("❌ Неверный ID.")
            context.user_data["step"] = "admin_panel"
            await self._send_menu(message.chat_id, context)

        elif step == "admin_activate_max":
            try:
                tg_id = int(text.strip())
                await self.db.activate_subscription(tg_id, tier="max")
                await message.reply_text(f"💎 Подписка MAX активирована для {tg_id}!\nВключены автоматизация расписания и сводные отчёты.")
                try:
                    await context.bot.send_message(
                        chat_id=tg_id,
                        text=(
                            "🎉 *Поздравляем! Вам активирован тариф MAX!*\n\n"
                            "💎 *Все премиальные функции доступны:*\n"
                            "• Безлимитная генерация документов\n"
                            "• Автопилот расписания и мониторинг\n"
                            "• Сводные отчёты по рабочим чатам"
                        ),
                        parse_mode=ParseMode.MARKDOWN
                    )
                except Exception:
                    pass
            except Exception:
                await message.reply_text("❌ Неверный ID.")
            context.user_data["step"] = "admin_panel"
            await self._send_menu(message.chat_id, context)

        elif step == "admin_deactivate":
            try:
                tg_id = int(text.strip())
                await self.db.deactivate_subscription(tg_id)
                await message.reply_text(f"✅ Подписка отменена для {tg_id}")
            except Exception:
                await message.reply_text("❌ Неверный ID.")
            context.user_data["step"] = "admin_panel"
            await self._send_menu(message.chat_id, context)

        elif step == "admin_reset":
            try:
                tg_id = int(text)
            except ValueError:
                await message.reply_text("❌ Неверный Telegram ID. Введите число.")
                return

            user = await self.db.get_user(tg_id)
            if not user:
                await message.reply_text("❌ Пользователь с таким Telegram ID не найден.")
                return

            context.user_data["step"] = "admin_panel"
            kb = [
                [InlineKeyboardButton("Да, сбросить", callback_data=f"admin_reset_confirm_{tg_id}")],
                [InlineKeyboardButton("Отмена", callback_data="admin_reset_cancel")],
            ]
            await message.reply_text(
                "Сбросить профиль и онбординг пользователя?\n"
                "Пользователь останется в базе. Оплата, PRO-доступ, история оплат и реферальные бонусы сохранятся",
                reply_markup=InlineKeyboardMarkup(kb)
            )

        elif step == "admin_broadcast":
            users = await self.db.get_all_users(limit=100000)
            sent, failed = 0, 0
            for u in users:
                try:
                    try:
                        await context.bot.send_message(chat_id=u["tg_id"], text=text, parse_mode=ParseMode.MARKDOWN)
                    except BadRequest as e:
                        if "parse entities" in str(e).lower():
                            await context.bot.send_message(chat_id=u["tg_id"], text=text)
                        else:
                            raise
                    sent += 1
                except Exception:
                    failed += 1
                await asyncio.sleep(0.05)  # лимит Telegram ~30 сообщений/сек
            context.user_data["step"] = "admin_panel"
            await message.reply_text(f"✅ Доставлено: {sent}\n❌ Не доставлено: {failed}")
            await self._send_menu(message.chat_id, context)

        elif step == "admin_sample_text":
            doc_type = context.user_data.get("sample_doc_type", "")
            doc_lang = context.user_data.get("sample_lang", "ru")
            title = DOC_NAMES.get("ru", {}).get(doc_type, doc_type)

            if len(text) < 50:
                await message.reply_text("⚠️ Слишком короткий образец. Пришлите полный текст документа (минимум 50 символов).")
                return

            await self.db.add_sample(
                doc_type=doc_type, lang=doc_lang, content=text,
                title=title, added_by=update.effective_user.id
            )
            context.user_data["step"] = "admin_panel"
            kb = [
                [InlineKeyboardButton("➕ Добавить ещё", callback_data="admin_samples_add")],
                [InlineKeyboardButton("📚 Список образцов", callback_data="admin_samples_list")],
                [InlineKeyboardButton("← Главное меню", callback_data="admin_menu")],
            ]
            await message.reply_text(
                f"✅ Образец «{title}» ({doc_lang}) сохранён!\n\n"
                f"Теперь бот будет использовать его как эталон при генерации этого типа документов.",
                reply_markup=InlineKeyboardMarkup(kb)
            )

    async def _send_menu(self, chat_id, context):
        await context.bot.send_message(
            chat_id=chat_id,
            text="🛠 *Админ-панель Docura.kz*",
            reply_markup=InlineKeyboardMarkup(self._main_keyboard()),
            parse_mode=ParseMode.MARKDOWN
        )

    async def _show_menu(self, query):
        await _safe_edit(query, 
            "🛠 *Админ-панель Docura.kz*",
            reply_markup=InlineKeyboardMarkup(self._main_keyboard()),
            parse_mode=ParseMode.MARKDOWN
        )

    def _main_keyboard(self):
        return [
            [InlineKeyboardButton("📊 Статистика", callback_data="admin_stats")],
            [InlineKeyboardButton("🔻 Воронка: где уходят", callback_data="admin_funnel")],
            [InlineKeyboardButton("💬 Спросить ушедших", callback_data="admin_winback")],
            [InlineKeyboardButton("👥 Все пользователи", callback_data="admin_users")],
            [InlineKeyboardButton("⭐ PRO", callback_data="admin_users_pro"),
             InlineKeyboardButton("🆓 Free", callback_data="admin_users_free")],
            [InlineKeyboardButton("🧸 Садики", callback_data="admin_users_kg")],
            [InlineKeyboardButton("⏳ Не завершили регистрацию", callback_data="admin_users_unregistered")],
            [InlineKeyboardButton("📄 Последние документы", callback_data="admin_docs")],
            [InlineKeyboardButton("📨 Пригласить незарегистрированных", callback_data="admin_broadcast_unregistered")],
            [InlineKeyboardButton("🎓 Обучить бота (образцы)", callback_data="admin_samples")],
            [InlineKeyboardButton("📢 Рассылка", callback_data="admin_broadcast")],
            [InlineKeyboardButton("🏢 Садики и школы (B2B)", callback_data="admin_orgs")],
            [InlineKeyboardButton("💳 Активировать PRO", callback_data="admin_activate_btn"),
             InlineKeyboardButton("💎 Активировать MAX", callback_data="admin_activate_max_btn")],
            [InlineKeyboardButton("🔓 Снять подписку", callback_data="admin_deactivate_btn"),
             InlineKeyboardButton("♻️ Сбросить аккаунт", callback_data="admin_reset_btn")],
        ]

    async def _show_orgs(self, query, context):
        orgs = await self.db.list_orgs()
        bot_name = (await context.bot.get_me()).username
        lines = ["🏢 Садики и школы (B2B)\n"]
        kb = []
        for o in orgs:
            state = "✅" if o["active"] else "⏸"
            lines.append(
                f"{state} {o['name']} — педагогов {o['members']}/{o['seats']}, "
                f"документов за 30 дней: {o['docs_30d']}\nhttps://t.me/{bot_name}?start=org_{o['code']}\n")
            kb.append([InlineKeyboardButton(
                ("⏸ Выключить " if o["active"] else "▶️ Включить ") + o["name"][:30],
                callback_data=("admin_org_off_" if o["active"] else "admin_org_on_") + o["code"])])
        if not orgs:
            lines.append("Пока нет. Нажмите «Подключить», чтобы получить ссылку для педагогов.")
        kb.append([InlineKeyboardButton("➕ Подключить садик/школу", callback_data="admin_org_new")])
        kb.append([InlineKeyboardButton("← Назад", callback_data="admin_menu")])
        await query.message.reply_text("\n".join(lines), reply_markup=InlineKeyboardMarkup(kb),
                                       disable_web_page_preview=True)

    async def _show_funnel(self, query, days):
        r = await self.db.get_funnel_report(days)
        base = r["started"] or 1

        def line(label, n, prev=None):
            pct = f"{n * 100 / base:.0f}%"
            drop = ""
            if prev is not None and prev > n:
                drop = f"  ▼ −{prev - n}"
            return f"{label}: *{n}* ({pct}){drop}\n"

        period = "за 30 дней" if days else "за всё время"
        text = f"🔻 *Воронка новых пользователей {period}*\n{'─'*22}\n\n"
        text += line("1. Нажали /start", r["started"])
        text += line("2. Выбрали язык", r["lang"], r["started"])
        text += line("3. Выбрали школа/садик", r["role"], r["lang"])
        text += line("4. Выбрали документ", r["chose_doc"], r["role"])
        text += line("5. Получили 1-й документ", r["doc1"], r["chose_doc"])
        text += line("6. Сделали 2-й документ", r["doc2"], r["doc1"])
        text += line("7. Оплатили", r["paid"], r["doc2"])
        text += f"\nЗаполнили анкету (ФИО): *{r['profile']}*\n"
        probs = r.get("problems") or {}
        if probs:
            text += (f"⚠️ Ошибка генерации: *{probs.get('generation_failed', 0)}* чел.  "
                     f"💳 Упёрлись в оплату: *{probs.get('paywall_shown', 0)}* чел.\n")
        if r.get("sources"):
            text += "\n🔗 *Откуда пришли (нажали /start → получили документ):*\n"
            for row in r["sources"]:
                text += f"  • {_esc(row['source'][2:])}: {row['started']} → {row['doc1']}\n"
        if r["stuck"]:
            text += "\n🧱 *На каком шаге остановились те, у кого 0 документов:*\n"
            for row in r["stuck"]:
                text += f"  • {_esc(_funnel_step_label(row['step']))}: {row['c']}\n"
        if r["feedback"]:
            from handlers.feedback import REASONS
            text += "\n💬 *Ответы на опрос:*\n"
            for row in r["feedback"]:
                label = REASONS.get(row["reason"], ("своими словами",))[0]
                text += f"  • {_esc(label)}: {row['c']}\n"
            for row in r.get("feedback_texts") or []:
                text += f"  «{_esc(row['text'][:160])}»\n"
        other = "admin_funnel" if not days else "admin_funnel_all"
        kb = [[InlineKeyboardButton("За 30 дней" if not days else "За всё время", callback_data=other)],
              [InlineKeyboardButton("💬 Спросить ушедших", callback_data="admin_winback")],
              [InlineKeyboardButton("← Назад", callback_data="admin_menu")]]
        await _safe_edit(query, text, reply_markup=InlineKeyboardMarkup(kb), parse_mode=ParseMode.MARKDOWN)

    async def _show_stats(self, query):
        stats = await self.db.get_admin_stats()
        text = (
            f"📊 *Статистика Docura.kz*\n{'─'*22}\n\n"
            f"👥 Пользователей всего: *{stats['total_users']}*\n"
            f"📈 За неделю: *+{stats.get('week_users', 0)}*\n\n"
            f"⭐ PRO подписчиков: *{stats['subscribed']}*\n"
            f"📊 Конверсия: *{(stats['subscribed'] / stats['total_users'] * 100) if stats['total_users'] else 0:.1f}%*\n"
            f"💰 Доход/мес: *{stats['revenue']:,} тг*\n\n"
            f"📄 Документов всего: *{stats['total_docs']}*\n"
            f"📄 Сегодня: *{stats['today_docs']}*\n\n"
            f"🏆 *Топ документов:*\n"
        )
        for row in stats["top_docs"]:
            text += f"  • {_esc(DOC_NAMES.get('ru', {}).get(row[0], row[0]))}: {row[1]} шт.\n"
        kb = [[InlineKeyboardButton("← Назад", callback_data="admin_menu")]]
        await _safe_edit(query, text, reply_markup=InlineKeyboardMarkup(kb), parse_mode=ParseMode.MARKDOWN)

    async def _show_users(self, query, filt="all", page=0):
        page = max(0, page)
        page_size = 20
        titles = {
            "all": "👥 Все пользователи",
            "pro": "⭐ PRO пользователи",
            "max": "💎 MAX пользователи",
            "free": "🆓 Бесплатные пользователи",
            "kg": "🧸 Воспитатели садиков",
            "unregistered": "⏳ Не завершили регистрацию",
        }
        title = titles.get(filt, titles["all"])
        users = await self.db.get_all_users(limit=page_size + 1, offset=page * page_size, filt=filt)
        has_next = len(users) > page_size
        users = users[:page_size]
        if not users:
            lines = [f"{title}\n\nНикого не найдено."]
        else:
            lines = [f"*{title}* · стр. {page + 1}\n"]
            for u in users:
                tier = (u.get("tier") or "pro").upper() if u.get("subscribed") else ""
                sub = f"💎{tier}" if tier == "MAX" else "⭐PRO" if tier == "PRO" else "🆓"
                role_emoji = "🧸" if u.get("role") == "kindergarten" else "🏫"
                lines.append(
                    f"{sub} {role_emoji} `{u['tg_id']}` — {_esc(u.get('name') or 'без имени')}\n"
                    f"   {_esc(u.get('school') or '—')} | докум: {u.get('free_used', 0)}"
                )

        kb = [
            [InlineKeyboardButton("⭐ PRO", callback_data="admin_users_pro"),
             InlineKeyboardButton("💎 MAX", callback_data="admin_users_max"),
             InlineKeyboardButton("🆓 Free", callback_data="admin_users_free")],
            [InlineKeyboardButton("🧸 Садики", callback_data="admin_users_kg"),
             InlineKeyboardButton("👥 Все", callback_data="admin_users")],
            [InlineKeyboardButton("⏳ Не завершили регистрацию", callback_data="admin_users_unregistered")],
        ]
        kb.extend([[InlineKeyboardButton(f"👤 {u['tg_id']}", callback_data=f"admin_user_{u['tg_id']}")] for u in users])
        kb += [
            [InlineKeyboardButton("🏢 Садики и школы (B2B)", callback_data="admin_orgs")],
            [InlineKeyboardButton("💳 Активировать PRO", callback_data="admin_activate_btn"),
             InlineKeyboardButton("💎 Активировать MAX", callback_data="admin_activate_max_btn")],
            [InlineKeyboardButton("← Назад", callback_data="admin_menu")],
        ]
        page_buttons = []
        if page > 0:
            page_buttons.append(InlineKeyboardButton("◀️", callback_data=f"admin_users_page_{filt}_{page - 1}"))
        if has_next:
            page_buttons.append(InlineKeyboardButton("▶️", callback_data=f"admin_users_page_{filt}_{page + 1}"))
        if page_buttons:
            kb.insert(0, page_buttons)
        text = "\n".join(lines)
        if len(text) > 4000:
            text = text[:3900] + "\n\n_...обрезано_"
        await _safe_edit(query, text, reply_markup=InlineKeyboardMarkup(kb), parse_mode=ParseMode.MARKDOWN)

    async def _show_recent_docs(self, query):
        docs = await self.db.get_recent_documents(limit=15)
        if not docs:
            lines = ["📄 *Последние документы*\n\nПока нет."]
        else:
            lines = ["📄 *Последние документы:*\n"]
            for d in docs:
                date = str(d["created_at"])[:16] if d.get("created_at") else "—"
                lines.append(f"📄 {_esc(d.get('doc_name'))}\n   👤 `{d.get('teacher_id')}` | ⭐{d.get('score', 0)}/100 | {date}")
        kb = [[InlineKeyboardButton("← Назад", callback_data="admin_menu")]]
        text = "\n".join(lines)
        if len(text) > 4000:
            text = text[:3900] + "\n\n_...обрезано_"
        await _safe_edit(query, text, reply_markup=InlineKeyboardMarkup(kb), parse_mode=ParseMode.MARKDOWN)

    async def _show_user_detail(self, query, tg_id):
        user = await self.db.get_user(tg_id)
        if not user:
            await _safe_edit(query, "Пользователь не найден.")
            return
        docs = await self.db.get_history(tg_id, limit=10)
        events = await self.db.get_user_funnel_events(tg_id, limit=10)
        event_names = {"start": "старт", "doc_type_chosen": "выбор документа", "doc_generated": "документ создан"}
        lines = [
            f"👤 *Пользователь* `{tg_id}`",
            f"Регистрация: {'завершена' if user.get('name') else 'не завершена'}",
            f"Имя: {_esc(user.get('name') or '—')} | роль: {_esc(user.get('role') or '—')}",
            f"Последний визит: {_esc(user.get('last_active_at') or 'не записан')}",
            f"Последний шаг воронки: {_esc(_funnel_step_label(user.get('funnel_step')))}",
            "",
            "*Последний зафиксированный этап:*",
        ]
        if events:
            for event in events[:5]:
                extra = f" — {_esc(event.get('doc_type'))}" if event.get("doc_type") else ""
                lines.append(f"• {event_names.get(event['event'], event['event'])}{extra} · {str(event.get('created_at') or '')[:16]}")
        else:
            lines.append("• Событий пока нет")
        lines.extend(["", "*Документы пользователя:*"])
        kb = []
        for doc in docs:
            lines.append(f"• {_esc(doc.get('doc_name'))} · {str(doc.get('created_at') or '')[:16]}")
            kb.append([InlineKeyboardButton(f"📄 {doc['id']} · {str(doc.get('doc_name') or 'Документ')[:30]}", callback_data=f"admin_doc_{doc['id']}")])
        kb.append([InlineKeyboardButton("← К пользователям", callback_data="admin_users")])
        await _safe_edit(query, "\n".join(lines)[:3900], reply_markup=InlineKeyboardMarkup(kb), parse_mode=ParseMode.MARKDOWN)

    async def _show_document(self, query, document_id):
        document = await self.db.get_document(document_id)
        if not document:
            await _safe_edit(query, "Документ не найден.")
            return
        body = str(document.get("content") or "")
        header = f"📄 {document.get('doc_name') or 'Документ'} · ID {document_id}\nПользователь: {document.get('teacher_id')}\n\n"
        chunks = [header + body[i:i + 3500] for i in range(0, max(len(body), 1), 3500)]
        for chunk in chunks:
            await query.message.reply_text(chunk)

    async def _show_samples_menu(self, query):
        samples = await self.db.get_all_samples(limit=200)
        text = (
            f"🎓 *Обучение бота*\n{'─'*22}\n\n"
            f"Загружено образцов: *{len(samples)}*\n\n"
            f"Загрузи реальный, качественный документ (школьный или садиковский) — бот будет "
            f"генерировать новые документы того же типа, ориентируясь на стиль и структуру твоего образца.\n\n"
            f"Чем больше хороших образцов — тем точнее генерация."
        )
        kb = [
            [InlineKeyboardButton("➕ Загрузить образец", callback_data="admin_samples_add")],
            [InlineKeyboardButton("📚 Список образцов", callback_data="admin_samples_list")],
            [InlineKeyboardButton("← Назад", callback_data="admin_menu")],
        ]
        await _safe_edit(query, text, reply_markup=InlineKeyboardMarkup(kb), parse_mode=ParseMode.MARKDOWN)

    async def _show_doc_type_picker(self, query, page=0):
        per_page = 8
        start = page * per_page
        chunk = ALL_DOC_TYPES[start:start + per_page]
        names = DOC_NAMES.get("ru", {})

        kb = [[InlineKeyboardButton(names.get(d, d), callback_data=f"admin_samples_pick_{d}")] for d in chunk]

        nav = []
        if page > 0:
            nav.append(InlineKeyboardButton("◀️", callback_data=f"admin_samples_page_{page-1}"))
        if start + per_page < len(ALL_DOC_TYPES):
            nav.append(InlineKeyboardButton("▶️", callback_data=f"admin_samples_page_{page+1}"))
        if nav:
            kb.append(nav)
        kb.append([InlineKeyboardButton("← Назад", callback_data="admin_samples")])

        await _safe_edit(query, 
            "📄 Выберите тип документа для образца (школа + садик):",
            reply_markup=InlineKeyboardMarkup(kb)
        )

    async def _show_samples_list(self, query):
        samples = await self.db.get_all_samples(limit=30)
        if not samples:
            kb = [
                [InlineKeyboardButton("➕ Загрузить образец", callback_data="admin_samples_add")],
                [InlineKeyboardButton("← Назад", callback_data="admin_samples")],
            ]
            await _safe_edit(query, "📚 Образцов пока нет.", reply_markup=InlineKeyboardMarkup(kb))
            return

        lines = ["📚 *Загруженные образцы:*\n"]
        kb = []
        names = DOC_NAMES.get("ru", {})
        for s in samples:
            status = "✅" if s.get("is_active") else "⏸"
            doc_name = names.get(s["doc_type"], s["doc_type"])
            lines.append(f"{status} #{s['id']} {_esc(doc_name)} ({s['lang']}) — {str(s['created_at'])[:10]}")
            kb.append([
                InlineKeyboardButton(f"#{s['id']} {'Выкл' if s.get('is_active') else 'Вкл'}", callback_data=f"admin_sample_toggle_{s['id']}"),
                InlineKeyboardButton("🗑", callback_data=f"admin_sample_del_{s['id']}"),
            ])
        kb.append([InlineKeyboardButton("← Назад", callback_data="admin_samples")])

        text = "\n".join(lines)
        if len(text) > 3500:
            text = text[:3400] + "\n\n_...обрезано_"
        await _safe_edit(query, text, reply_markup=InlineKeyboardMarkup(kb), parse_mode=ParseMode.MARKDOWN)

