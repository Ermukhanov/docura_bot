"""Видео-инструкция: одно короткое видео на русском и на казахском, играет прямо в Telegram."""
import logging
import os

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

VIDEO_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static", "video")
logger = logging.getLogger(__name__)


def video_path(lang: str) -> str:
    return os.path.join(VIDEO_DIR, "howto_kz.mp4" if lang == "kz" else "howto_ru.mp4")


def has_video(lang: str) -> bool:
    return os.path.exists(video_path(lang))


def video_row(lang: str) -> list:
    """Строка с кнопкой. Нет файла — нет кнопки."""
    if not has_video(lang):
        return []
    return [[InlineKeyboardButton("🎬 Видео-инструкция" if lang != "kz" else "🎬 Видео нұсқаулық", callback_data="howto_video")]]


class HowtoHandler:
    def __init__(self, db):
        self.db = db

    async def send(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Команда /video и кнопка. Повторно отправляем по file_id, без новой загрузки."""
        query = update.callback_query
        if query:
            await query.answer()
        user = await self.db.get_user(update.effective_user.id) or {}
        lang = "kz" if user.get("lang") == "kz" else "ru"
        message = update.effective_message
        if not has_video(lang):
            await message.reply_text("Видео скоро появится." if lang == "ru" else "Видео жақында шығады.")
            return
        ru = lang == "ru"
        caption = ("Как сделать первый документ. Теперь попробуйте сами 👇" if ru else "Алғашқы құжатты қалай жасау керек. Енді өзіңіз байқап көріңіз 👇\n\nДауыс: ISSAI KazakhTTS2, CC BY 4.0")
        markup = InlineKeyboardMarkup([[InlineKeyboardButton("🧸 Циклограмма на неделю" if ru else "🧸 Апталық циклограмма", callback_data="onboard_doc_cycle")]])
        cache = context.bot_data.setdefault("howto_file_ids", {})
        kwargs = dict(caption=caption, reply_markup=markup, supports_streaming=True, width=1080, height=1920)
        if cache.get(lang):
            try:
                await message.reply_video(cache[lang], **kwargs)
                return
            except Exception as exc:
                logger.warning("howto file_id failed: %s", exc)
                cache.pop(lang, None)
        with open(video_path(lang), "rb") as f:
            sent = await message.reply_video(f, read_timeout=120, write_timeout=120, **kwargs)
        if sent and getattr(sent, "video", None):
            cache[lang] = sent.video.file_id
