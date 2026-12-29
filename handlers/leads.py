"""Заявка от садика с сайта: t.me/docurakz_bot?start=sadik. Одно сообщение, сразу владельцу."""
import logging
import os

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

logger = logging.getLogger(__name__)
STEP = "lead_org"


def admin_ids() -> list[int]:
    from handlers.admin import ADMIN_IDS
    return list(ADMIN_IDS)


def _lang(user, tg_user) -> str:
    code = (user or {}).get("lang") or (getattr(tg_user, "language_code", None) or "ru")
    return "kz" if code in ("kz", "kk") else "ru"


async def start(update, context, db):
    lang = _lang(await db.get_user(update.effective_user.id), update.effective_user)
    context.user_data["step"] = STEP
    await update.effective_message.reply_text(
        "🏫 Балабақшаны қосу\n\nБір хабарламада жазыңыз: балабақша атауы, қала, педагогтер саны және телефон. Біз өзіміз хабарласамыз."
        if lang == "kz" else
        "🏫 Подключить садик\n\nНапишите одним сообщением: название садика, город, сколько педагогов и телефон. Мы сами свяжемся с вами.")


async def handle_text(update, context, db):
    tg = update.effective_user
    msg = update.effective_message
    lang = _lang(await db.get_user(tg.id), tg)
    text = (msg.text or "").strip()[:1500]
    if len(text) < 5:
        await msg.reply_text("Балабақша атауы мен телефонды жазыңыз." if lang == "kz" else "Напишите название садика и телефон.")
        return
    contact = f"@{tg.username}" if tg.username else f"ID {tg.id}"
    sent = 0
    for admin in admin_ids():
        try:
            await context.bot.send_message(admin, f"🏫 Новая заявка садика\n\n{text}\n\nОт: {tg.full_name}, {contact}")
            sent += 1
        except Exception as exc:
            logger.error("lead to admin %s failed: %s", admin, exc)
    if not sent:  # заявку не доставили: не говорим, что всё хорошо, и оставляем шаг
        await msg.reply_text("Өтініш жіберілмеді. Бір минуттан кейін қайта жіберіңіз немесе docurakz@gmail.com поштасына жазыңыз."
                             if lang == "kz" else "Заявка не отправилась. Попробуйте ещё раз через минуту или напишите на docurakz@gmail.com.")
        return
    context.user_data["step"] = None
    await db.log_funnel_event(tg.id, "org_lead")
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("🏠 Ботты көру" if lang == "kz" else "🏠 Посмотреть бота", callback_data="menu_main")]])
    user = await db.get_user(tg.id)
    await msg.reply_text("Рахмет, өтінішіңіз қабылданды. Жақында хабарласамыз." if lang == "kz" else "Спасибо, заявка у нас. Скоро свяжемся.",
                         reply_markup=kb if user and user.get("role") else None)
