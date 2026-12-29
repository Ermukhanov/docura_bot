import re
import os
import base64
import aiosqlite
import json
import anthropic
from urllib.parse import quote
from datetime import datetime
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes
from telegram.constants import ParseMode
from handlers.texts import t
from handlers.rag_base import get_system_prompt, SELF_EVAL_PROMPT, ensure_ai_disclaimer
from database import Database, free_limit_for
from handlers.doc_schemas import build_structure_instruction, localize_labels, fix_title, register_titles
from handlers.doc_questions import get_questions
from handlers.chat_utils import typing_action, now_local

# Единый реестр подключаемых документов. Остальные типы продолжают работать
# через существующие DOC_QUESTIONS и общий генератор.
REGISTRY_QUESTIONS = {
    "ru": {
        "kg_activity_summary": [{"key": "topic", "q": "Тема занятия?"}, {"key": "age_group", "q": "Группа и возраст?"}, {"key": "goals", "q": "Что дети должны понять или уметь?"}, {"key": "materials", "q": "Какие материалы реально есть? Если нет — напишите «нет»."}],
        "kg_individual_development_card": [{"key": "child_name", "q": "ФИО ребенка?"}, {"key": "birth_year_age", "q": "Год рождения и возраст?"}, {"key": "group", "q": "Группа?"}, {"key": "school_year", "q": "Учебный год?"}, {"key": "observations", "q": "Есть реальные наблюдения или нужен пустой бланк?"}],
        "lesson_plan": [{"key": "subject_class", "q": "Предмет и класс?"}, {"key": "topic", "q": "Тема урока?"}, {"key": "goals", "q": "Цели обучения знаете? Если да — напишите. Если нет — напишите «автоматически»."}, {"key": "date", "q": "Дата и длительность урока?"}],
        "calendar_plan": [{"key": "subject_class", "q": "Предмет и класс?"}, {"key": "period", "q": "На какой период: четверть, месяц или год?"}, {"key": "textbook", "q": "Учебник или программа? Если не знаете — напишите «стандартная программа МОН РК»."}, {"key": "hours_per_week", "q": "Часов в неделю? Если не знаете — напишите «не знаю»."}],
    },
    "kz": {
        "kg_activity_summary": [{"key": "topic", "q": "ҰОҚ тақырыбы?"}, {"key": "age_group", "q": "Топ және жасы?"}, {"key": "goals", "q": "Балалар нені түсінуі немесе меңгеруі керек?"}, {"key": "materials", "q": "Нақты бар материалдар? Жоқ болса «жоқ» деп жазыңыз."}],
        "kg_individual_development_card": [{"key": "child_name", "q": "Баланың аты-жөні?"}, {"key": "birth_year_age", "q": "Туған жылы және жасы?"}, {"key": "group", "q": "Тобы?"}, {"key": "school_year", "q": "Оқу жылы?"}, {"key": "observations", "q": "Нақты бақылау бар ма, әлде бос үлгі керек пе?"}],
        "lesson_plan": [{"key": "subject_class", "q": "Пән және сынып?"}, {"key": "topic", "q": "Сабақ тақырыбы?"}, {"key": "goals", "q": "Оқу мақсаттарын білесіз бе? Иә болса — жазыңыз. Білмесеңіз, «автоматты» деп жазыңыз."}, {"key": "date", "q": "Сабақ күні және ұзақтығы?"}],
        "calendar_plan": [{"key": "subject_class", "q": "Пән және сынып?"}, {"key": "period", "q": "Қандай кезеңге: тоқсанға, айға немесе жылға?"}, {"key": "textbook", "q": "Оқулық немесе бағдарлама? Білмесеңіз, «ҚР ОАМ стандартты бағдарламасы» деп жазыңыз."}, {"key": "hours_per_week", "q": "Аптасына неше сағат? Білмесеңіз, «білмеймін» деп жазыңыз."}],
    },
    "en": {
        "kg_activity_summary": [{"key": "topic", "q": "Activity topic?"}, {"key": "age_group", "q": "Group and age?"}, {"key": "goals", "q": "What should children understand or learn?"}, {"key": "materials", "q": "Which materials are actually available? If none, write “none”."}],
        "kg_individual_development_card": [{"key": "child_name", "q": "Child’s full name?"}, {"key": "birth_year_age", "q": "Birth year and age?"}, {"key": "group", "q": "Group?"}, {"key": "school_year", "q": "Academic year?"}, {"key": "observations", "q": "Do you have real observations or need a blank form?"}],
        "lesson_plan": [{"key": "subject_class", "q": "Subject and class?"}, {"key": "topic", "q": "Lesson topic?"}, {"key": "goals", "q": "Learning objectives, if known?"}, {"key": "date", "q": "Lesson date and duration?"}],
        "calendar_plan": [{"key": "subject_class", "q": "Subject and class?"}, {"key": "period", "q": "Period?"}, {"key": "textbook", "q": "Textbook or curriculum?"}, {"key": "hours_per_week", "q": "Hours per week?"}],
    },
}

# ══════════════════════════════════════════════════════════════
# ВОПРОСЫ ДЛЯ ДОКУМЕНТОВ УЧИТЕЛЯ (школа)
# ══════════════════════════════════════════════════════════════
DOC_QUESTIONS = {
    "ru": {
        "lesson_plan": [
            {"key": "subject_class", "q": "📚 Предмет и класс?\n\n_Пример: Математика, 7А_"},
            {"key": "topic",         "q": "📖 Тема урока?"},
            {"key": "duration",      "q": "⏱ Длительность?\n\n_Пример: 45 минут_"},
            {"key": "goals",         "q": "🎯 Цели обучения знаете? Если да — напишите.\n\n_Если нет — напишите «автоматически»_"},
        ],
        "calendar_plan": [
            {"key": "subject_class",  "q": "📚 Предмет и класс?\n\n_Пример: Алгебра, 8А_"},
            {"key": "period",         "q": "📅 На какой период?\n\n_Пример: четверть, месяц или год_"},
            {"key": "textbook",       "q": "📘 Учебник или программа?\n\n_Если не знаете — напишите «стандартная программа МОН РК»_"},
            {"key": "hours_per_week", "q": "⏰ Часов в неделю?\n\n_Если не знаете — напишите «не знаю»_"},
        ],
        "lesson_summary": [
            {"key": "subject_class", "q": "📚 Предмет и класс?"},
            {"key": "topic",         "q": "📖 Тема урока?"},
            {"key": "key_points",    "q": "🔑 Ключевые моменты?\n\n_Или напишите «автоматически»_"},
        ],
        "monthly_report": [
            {"key": "period",      "q": "📅 За какой период?\n\n_Пример: Декабрь 2026_"},
            {"key": "classes",     "q": "🏫 Классы?\n\n_Пример: 7А, 8Б, 9В_"},
            {"key": "performance", "q": "📊 Успеваемость?\n\n_Пример: 7А — 65%/90%, 8Б — 70%/95%\n(% качества / % успеваемости)_"},
            {"key": "extra",       "q": "🏆 Внеклассные мероприятия, олимпиады?\n\n_Если нет — напишите «нет»_"},
        ],
        "control_analysis": [
            {"key": "subject_class", "q": "📚 Предмет и класс?"},
            {"key": "date",          "q": "📅 Дата контрольной работы?"},
            {"key": "results",       "q": "📊 Сколько учеников получили каждую оценку?\n\n_Формат: 5 — N учеников, 4 — N учеников и так далее. Пример: 5 — 3 ученика, 4 — 8 учеников, 3 — 5 учеников, 2 — 2 ученика._"},
            {"key": "topic",         "q": "📖 Тема контрольной работы?"},
        ],
        "sor_soch": [
            {"key": "sor_or_soch",   "q": "📋 СОР или СОЧ?\n\n_Напишите СОР или СОЧ_"},
            {"key": "subject_class", "q": "📚 Предмет и класс?"},
            {"key": "section_topic", "q": "📖 Раздел или тема?"},
            {"key": "max_score",     "q": "🔢 Максимальный балл?\n\n_Обычно 10 или 15_"},
            {"key": "criteria",      "q": "📊 Есть готовые критерии? Если да — напишите.\n\n_Если нет — напишите «автоматически»_"},
        ],
        "sor_soch_analysis": [
            {"key": "sor_or_soch",   "q": "📋 Анализ СОР или СОЧ?"},
            {"key": "subject_class", "q": "📚 Предмет и класс?"},
            {"key": "date",          "q": "📅 Дата проведения?"},
            {"key": "results",       "q": "📊 Результаты по баллам?\n\n_Пример: 5уч.-10-12б, 8уч.-7-9б, 4уч.-4-6б, 2уч.-0-3б_"},
            {"key": "typical_errors","q": "⚠️ Типичные ошибки класса?\n\n_Или напишите «автоматически»_"},
        ],
        "characteristic": [
            {"key": "student_name", "q": "👤 ФИО ученика и класс?\n\n_Или выберите из базы ниже_"},
            {"key": "performance",  "q": "📊 Успеваемость?\n\n_Пример: отличник, хорошист, троечник_"},
            {"key": "behavior",     "q": "😊 Поведение и характер?\n\n_Пример: дисциплинированный, активный_"},
            {"key": "activities",   "q": "🏆 Участие в мероприятиях?\n\n_Если нет — напишите «нет»_"},
            {"key": "purpose",      "q": "📋 Цель характеристики?\n\n_Пример: по месту требования_"},
        ],
        "absence_cert": [
            {"key": "student_name",  "q": "👤 ФИО ученика и класс?"},
            {"key": "absence_dates", "q": "📅 Даты отсутствия?\n\n_Пример: 14-16 января 2027_"},
            {"key": "reason",        "q": "❓ Причина?\n\n_Пример: болезнь (справка есть)_"},
        ],
        "discipline_act": [
            {"key": "student_name", "q": "👤 ФИО ученика и класс?"},
            {"key": "date",         "q": "📅 Дата нарушения?"},
            {"key": "violation",    "q": "⚠️ Описание нарушения?"},
            {"key": "witnesses",    "q": "👥 Свидетели?\n\n_Если нет — напишите «нет»_"},
        ],
        "gratitude_letter": [
            {"key": "student_name", "q": "👤 ФИО ученика и класс?"},
            {"key": "achievement",  "q": "🏆 За что награждается?\n\n_Пример: победа на олимпиаде по математике_"},
        ],
        "parent_letter": [
            {"key": "student_name", "q": "👤 ФИО ученика и класс?"},
            {"key": "topic",        "q": "📋 Тема письма?\n\n_Пример: успеваемость, поведение_"},
            {"key": "details",      "q": "📝 Детали письма?"},
        ],
        "vacation_request": [
            {"key": "vacation_type", "q": "🏖 Выберите вид отпуска:\n\n1 — Ежегодный трудовой, 56 дней\n2 — За свой счёт\n3 — Учебный отпуск\n\n_Пример: 1_"},
            {"key": "dates",         "q": "📅 Даты?\n\n_Пример: с 01.07.2027 по 25.08.2027_"},
        ],
        "explanation": [
            {"key": "absence_date", "q": "📅 Дата отсутствия или опоздания?\n\n_Пример: 15 января 2027_"},
            {"key": "reason",       "q": "❓ Причина?\n\n_Пример: болезнь, задержка транспорта_"},
            {"key": "documents",    "q": "📎 Есть подтверждающие документы?\n\n_Если нет — напишите «нет»_"},
        ],
        "announcement": [
            {"key": "event",    "q": "📢 Что за мероприятие?\n\n_Пример: родительское собрание, олимпиада_"},
            {"key": "datetime", "q": "📅 Дата и время?\n\n_Пример: 20 ноября, 18:00_"},
            {"key": "location", "q": "📍 Место проведения?\n\n_Пример: кабинет 205, актовый зал_"},
        ],

        # ── ДОКУМЕНТЫ ДЛЯ САДИКА ──
        "kg_thematic_plan": [
            {"key": "age_group",  "q": "👶 Возрастная группа?\n\n_Пример: средняя группа (4-5 лет)_"},
            {"key": "month",      "q": "📅 На какой месяц?\n\n_Пример: Январь 2027_"},
            {"key": "topics",     "q": "📋 Темы недель через запятую\n\n_Или напишите «по программе»_"},
        ],
        "kg_activity_summary": [
            {"key": "age_group", "q": "👶 Возрастная группа?"},
            {"key": "topic",     "q": "📖 Тема занятия (ОУД)?\n\n_Пример: «Осень золотая» (ознакомление с природой)_"},
            {"key": "goals",     "q": "🎯 Цель занятия?\n\n_Или напишите «автоматически»_"},
        ],
        "kg_perspective_plan": [
            {"key": "age_group", "q": "👶 Возрастная группа?"},
            {"key": "month",     "q": "📅 На какой месяц?\n\n_Пример: Январь 2027_"},
            {"key": "events",    "q": "🎉 Ключевые мероприятия месяца через запятую?\n\n_Или напишите «автоматически»_"},
        ],
        "kg_matinee_script": [
            {"key": "theme",     "q": "🎭 Тема утренника?\n\n_Пример: Новый год, 8 Марта, Наурыз_"},
            {"key": "age_group", "q": "👶 Возрастная группа?"},
            {"key": "date",      "q": "📅 Дата проведения?"},
            {"key": "roles",     "q": "🎬 Роли и участники?\n\n_Пример: Дед Мороз — воспитатель, Снегурочка — муз.руководитель, 5 детей-снежинок_"},
            {"key": "props",     "q": "🎁 Нужный реквизит?\n\n_Или напишите «автоматически»_"},
        ],
        "kg_monthly_report": [
            {"key": "period",    "q": "📅 За какой период?\n\n_Пример: Декабрь 2026_"},
            {"key": "age_group", "q": "👶 Группа?\n\n_Пример: старшая группа «Ромашка»_"},
            {"key": "progress",  "q": "📊 Освоение программы детьми (кратко)?\n\n_Пример: большинство детей усвоили материал по ФЭМП_"},
            {"key": "extra",     "q": "🏆 Мероприятия, утренники, конкурсы?\n\n_Если нет — напишите «нет»_"},
        ],
        "kg_monitoring": [
            {"key": "age_group", "q": "👶 Возрастная группа?"},
            {"key": "period",    "q": "📅 На какой месяц/срез?"},
            {"key": "skills",    "q": "📊 Что осваивали (по образовательным областям)?\n\n_Или напишите «автоматически» — возьму области по ГОСО_"},
            {"key": "results",   "q": "📈 Общий результат по группе?\n\n_Пример: 18 детей — высокий уровень, 6 — средний, 1 — низкий_"},
        ],
        "kg_child_characteristic": [
            {"key": "student_name", "q": "👤 Имя ребёнка, возраст, группа?\n\n_Пример: Данияр К., 5 лет, средняя группа «Солнышко»_"},
            {"key": "performance",  "q": "📊 Освоение программы?\n\n_Пример: хорошо усваивает материал_"},
            {"key": "behavior",     "q": "😊 Поведение и характер?\n\n_Пример: общительный, любознательный_"},
            {"key": "activities",   "q": "🏆 Достижения, участие в утренниках?\n\n_Если нет — напишите «нет»_"},
            {"key": "purpose",      "q": "📋 Цель характеристики?\n\n_Пример: для психолога, по месту требования_"},
        ],
        "kg_parent_letter": [
            {"key": "student_name", "q": "👤 Имя ребёнка и группа?"},
            {"key": "topic",        "q": "📋 Тема письма?\n\n_Пример: адаптация, поведение, успехи_"},
            {"key": "details",      "q": "📝 Детали письма?"},
        ],
        "kg_absence_cert": [
            {"key": "student_name",  "q": "👤 Имя ребёнка и группа?"},
            {"key": "absence_dates", "q": "📅 Даты отсутствия?"},
            {"key": "reason",        "q": "❓ Причина?\n\n_Пример: болезнь (справка есть)_"},
        ],
        "kg_vacation_request": [
            {"key": "vacation_type", "q": "🏖 Выберите вид отпуска:\n\n1 — Ежегодный трудовой\n2 — За свой счёт\n\n_Пример: 1_"},
            {"key": "dates",         "q": "📅 Даты?\n\n_Пример: с 01.07.2027 по 25.08.2027_"},
        ],
        "kg_explanation": [
            {"key": "absence_date", "q": "📅 Дата отсутствия или опоздания?"},
            {"key": "reason",       "q": "❓ Причина?"},
            {"key": "documents",    "q": "📎 Есть подтверждающие документы?\n\n_Если нет — напишите «нет»_"},
        ],
        "kg_announcement": [
            {"key": "event",    "q": "📢 Что за мероприятие?\n\n_Пример: утренник, родительское собрание_"},
            {"key": "datetime", "q": "📅 Дата и время?"},
            {"key": "location", "q": "📍 Место проведения?\n\n_Пример: музыкальный зал_"},
        ],

        # ── ОБЩИЕ ДОКУМЕНТЫ (доступны и школе, и саду) ──
        "parent_work_plan": [
            {"key": "period",  "q": "📅 На какой период план?\n\n_Пример: 2026-2027 учебный год_"},
            {"key": "group",   "q": "🏷 Класс/группа?"},
            {"key": "topics",  "q": "📋 Темы собраний по месяцам?\n\n_Или напишите «автоматически»_"},
        ],
        "upbringing_plan": [
            {"key": "period",  "q": "📅 На какой период план?"},
            {"key": "group",   "q": "🏷 Класс/группа?"},
            {"key": "directions", "q": "📋 Направления работы?\n\n_Пример: патриотическое, ЗОЖ, трудовое. Или «автоматически»_"},
        ],
        "parent_meeting_protocol": [
            {"key": "date",     "q": "📅 Дата собрания?"},
            {"key": "topic",    "q": "📋 Повестка дня?"},
            {"key": "attendees","q": "👥 Сколько человек присутствовало?"},
            {"key": "theses",   "q": "🗣 Кратко о чём говорили выступавшие?\n\n_Или напишите «автоматически»_"},
            {"key": "decision", "q": "✅ Итоговое решение собрания?"},
        ],
        "individual_work_plan": [
            {"key": "student_name", "q": "👤 ФИО/имя ребёнка и класс/группа?\n\n_Или выберите из базы ниже_"},
            {"key": "problem",      "q": "❓ В чём проблема / что нужно подтянуть?\n\n_Пример: отстаёт по чтению_"},
            {"key": "period",       "q": "📅 На какой период рассчитан план?"},
            {"key": "frequency",    "q": "⏰ Периодичность занятий?\n\n_Пример: 2 раза в неделю_"},
        ],
        "housing_survey_act": [
            {"key": "student_name",  "q": "👤 ФИО ребёнка и класс/группа?\n\n_Или выберите из базы ниже_"},
            {"key": "visit_date",    "q": "📅 Дата обследования?"},
            {"key": "commission",    "q": "👥 Состав комиссии?\n\n_Пример: педагог Иванова М.П., психолог Петрова А.Б._"},
            {"key": "family",        "q": "👨‍👩‍👧 Состав семьи?"},
            {"key": "conditions",    "q": "🏠 Условия проживания и рабочее место ребёнка?\n\n_Или напишите «автоматически» на основе состава семьи_"},
        ],
        "school_holiday_script": [
            {"key": "theme",  "q": "🎄 Какой праздник?\n\n_Пример: Новый год, Наурыз, 8 Марта_"},
            {"key": "group",  "q": "🏷 Для какого класса?\n\n_Пример: 5А_"},
            {"key": "date",   "q": "📅 Дата проведения?\n\n_Если не знаете, напишите «нет»_"},
            {"key": "roles",  "q": "🎬 Ведущие и участники?\n\n_Или напишите «автоматически»_"},
        ],
    },
    "kz": {
        "lesson_plan": [
            {"key": "subject_class", "q": "📚 Пән және сынып?\n\n_Мысалы: Математика, 7А_"},
            {"key": "topic",         "q": "📖 Сабақтың тақырыбы?"},
            {"key": "duration",      "q": "⏱ Ұзақтығы?\n\n_Мысалы: 45 минут_"},
            {"key": "goals",         "q": "🎯 Оқу мақсаттарын білесіз бе? Иә болса — жазыңыз.\n\n_Білмесеңіз, «автоматты» деп жазыңыз_"},
        ],
        "monthly_report": [
            {"key": "period",      "q": "📅 Қандай кезең?\n\n_Мысалы: Желтоқсан 2026_"},
            {"key": "classes",     "q": "🏫 Сыныптар?\n\n_Мысалы: 7А, 8Б, 9В_"},
            {"key": "performance", "q": "📊 Үлгерім?\n\n_Мысалы: 7А — 65%/90%_"},
            {"key": "extra",       "q": "🏆 Сыныптан тыс іс-шаралар?\n\n_Жоқ болса «жоқ» деп жазыңыз_"},
        ],
        "vacation_request": [
            {"key": "vacation_type", "q": "🏖 Демалыс түрін таңдаңыз:\n\n1 — Жыл сайынғы еңбек демалысы, 56 күн\n2 — Жалақысыз демалыс\n3 — Оқу демалысы\n\n_Мысалы: 1_"},
            {"key": "dates",         "q": "📅 Күндері?\n\n_Мысалы: 01.07.2027-ден 25.08.2027-ге дейін_"},
        ],
        "explanation": [
            {"key": "absence_date", "q": "📅 Болмаған күн?\n\n_Мысалы: 2027 жылғы 15 қаңтар_"},
            {"key": "reason",       "q": "❓ Себебі?\n\n_Мысалы: ауырып қалу_"},
            {"key": "documents",    "q": "📎 Растайтын құжаттар?\n\n_Жоқ болса «жоқ»_"},
        ],
        "characteristic": [
            {"key": "student_name", "q": "👤 Оқушының аты-жөні мен сыныбы?"},
            {"key": "performance",  "q": "📊 Үлгерімі?\n\n_Мысалы: үздік, жақсы_"},
            {"key": "behavior",     "q": "😊 Мінез-құлқы?"},
            {"key": "activities",   "q": "🏆 Іс-шараларға қатысуы?\n\n_Немесе «жоқ»_"},
            {"key": "purpose",      "q": "📋 Мінездеме мақсаты?\n\n_Мысалы: талап еткен жерге_"},
        ],
        "announcement": [
            {"key": "event",    "q": "📢 Іс-шара?\n\n_Мысалы: ата-аналар жиналысы_"},
            {"key": "datetime", "q": "📅 Күні мен уақыты?\n\n_Мысалы: 20 қараша, 18:00_"},
            {"key": "location", "q": "📍 Орны?\n\n_Мысалы: 205 кабинет_"},
        ],
        "absence_cert": [
            {"key": "student_name",  "q": "👤 Оқушының аты-жөні мен сыныбы?"},
            {"key": "absence_dates", "q": "📅 Болмаған күндер?"},
            {"key": "reason",        "q": "❓ Себебі?"},
        ],
        "lesson_summary": [
            {"key": "subject_class", "q": "📚 Пән және сынып?"},
            {"key": "topic",         "q": "📖 Тақырып?"},
            {"key": "key_points",    "q": "🔑 Негізгі тұстар немесе «автоматты»?"},
        ],
        "calendar_plan": [
            {"key": "subject_class",  "q": "📚 Пән және сынып?"},
            {"key": "period",         "q": "📅 Қандай кезеңге?\n\n_Мысалы: тоқсан, ай немесе жыл_"},
            {"key": "textbook",       "q": "📘 Оқулық немесе бағдарлама?\n\n_Білмесеңіз, «ҚР ОАМ стандартты бағдарламасы» деп жазыңыз_"},
            {"key": "hours_per_week", "q": "⏰ Аптасына неше сағат?\n\n_Білмесеңіз, «білмеймін» деп жазыңыз_"},
        ],
        "control_analysis": [
            {"key": "subject_class", "q": "📚 Пән және сынып?"},
            {"key": "date",          "q": "📅 Бақылау жұмысының күні?"},
            {"key": "results",       "q": "📊 Әр бағаны қанша оқушы алғанын жазыңыз.\n\n_Пішімі: 5 — N оқушы, 4 — N оқушы және т. б. Мысалы: 5 — 3 оқушы, 4 — 8 оқушы, 3 — 5 оқушы, 2 — 2 оқушы._"},
            {"key": "topic",         "q": "📖 Тақырыбы?"},
        ],
        "sor_soch": [
            {"key": "sor_or_soch",   "q": "📋 БЖБ немесе ТЖБ?"},
            {"key": "subject_class", "q": "📚 Пән және сынып?"},
            {"key": "section_topic", "q": "📖 Бөлім немесе тақырып?"},
            {"key": "max_score",     "q": "🔢 Ең жоғары балл?\n\n_Әдетте 10 немесе 15_"},
            {"key": "criteria",      "q": "📊 Дайын бағалау критерийлері бар ма? Бар болса — жазыңыз.\n\n_Жоқ болса, «автоматты» деп жазыңыз_"},
        ],
        "sor_soch_analysis": [
            {"key": "sor_or_soch",   "q": "📋 БЖБ немесе ТЖБ талдауы?"},
            {"key": "subject_class", "q": "📚 Пән және сынып?"},
            {"key": "date",          "q": "📅 Өткізілген күні?"},
            {"key": "results",       "q": "📊 Балл бойынша нәтижелер?"},
            {"key": "typical_errors","q": "⚠️ Сыныптың жиі қателері?\n\n_Немесе «автоматты»_"},
        ],
        "discipline_act": [
            {"key": "student_name", "q": "👤 Оқушының аты-жөні мен сыныбы?"},
            {"key": "date",         "q": "📅 Бұзылған күн?"},
            {"key": "violation",    "q": "⚠️ Бұзушылықтың сипаттамасы?"},
            {"key": "witnesses",    "q": "👥 Куәгерлер?\n\n_Жоқ болса «жоқ»_"},
        ],
        "gratitude_letter": [
            {"key": "student_name", "q": "👤 Оқушының аты-жөні мен сыныбы?"},
            {"key": "achievement",  "q": "🏆 Не үшін марапатталады?"},
        ],
        "parent_letter": [
            {"key": "student_name", "q": "👤 Оқушының аты-жөні мен сыныбы?"},
            {"key": "topic",        "q": "📋 Хат тақырыбы?"},
            {"key": "details",      "q": "📝 Мәліметтер?"},
        ],

        # ── САДИК (KZ) ──
        "kg_thematic_plan": [
            {"key": "age_group", "q": "👶 Жас тобы?"},
            {"key": "month",     "q": "📅 Қандай ай?"},
            {"key": "topics",    "q": "📋 Апталық тақырыптар немесе «бағдарлама бойынша»"},
        ],
        "kg_activity_summary": [
            {"key": "age_group", "q": "👶 Жас тобы?"},
            {"key": "topic",     "q": "📖 Сабақтың тақырыбы?"},
            {"key": "goals",     "q": "🎯 Сабақтың мақсаты немесе «автоматты»?"},
        ],
        "kg_perspective_plan": [
            {"key": "age_group", "q": "👶 Жас тобы?\n\n_Мысалы: ортаңғы топ (4-5 жас)_"},
            {"key": "month",     "q": "📅 Қандай ай?\n\n_Мысалы: Қаңтар 2027_"},
            {"key": "events",    "q": "🎉 Айдың негізгі іс-шаралары?\n\n_Немесе «автоматты»_"},
        ],
        "kg_matinee_script": [
            {"key": "theme",     "q": "🎭 Мерекенің тақырыбы?\n\n_Мысалы: Жаңа жыл, Наурыз_"},
            {"key": "age_group", "q": "👶 Жас тобы?\n\n_Мысалы: ортаңғы топ (4-5 жас)_"},
            {"key": "date",      "q": "📅 Күні?\n\n_Мысалы: 26 желтоқсан, 10:00_"},
            {"key": "roles",     "q": "🎬 Рөлдер мен қатысушылар?\n\n_Мысалы: Аяз Ата — тәрбиеші, Ақшақар — музыка жетекшісі_"},
            {"key": "props",     "q": "🎁 Керекті реквизит?\n\n_Немесе «автоматты»_"},
        ],
        "kg_monthly_report": [
            {"key": "period",    "q": "📅 Қандай кезең?\n\n_Мысалы: Желтоқсан 2026_"},
            {"key": "age_group", "q": "👶 Топ?\n\n_Мысалы: «Күншуақ» ересек тобы_"},
            {"key": "progress",  "q": "📊 Балалардың бағдарламаны меңгеруі (қысқаша)?\n\n_Мысалы: балалардың көбі бағдарламаны меңгерді_"},
            {"key": "extra",     "q": "🏆 Іс-шаралар, мерекелер?\n\n_Жоқ болса «жоқ»_"},
        ],
        "kg_monitoring": [
            {"key": "age_group", "q": "👶 Жас тобы?\n\n_Мысалы: ортаңғы топ (4-5 жас)_"},
            {"key": "period",    "q": "📅 Қандай ай/кезең?"},
            {"key": "skills",    "q": "📊 Қандай дағдылар бойынша?\n\n_Немесе «автоматты»_"},
            {"key": "results",   "q": "📈 Топ бойынша нәтиже?"},
        ],
        "kg_child_characteristic": [
            {"key": "student_name", "q": "👤 Баланың аты, жасы, тобы?\n\n_Мысалы: Данияр Қ., 5 жас, «Күншуақ» ортаңғы тобы_"},
            {"key": "performance",  "q": "📊 Бағдарламаны меңгеруі?\n\n_Мысалы: материалды жақсы меңгереді_"},
            {"key": "behavior",     "q": "😊 Мінез-құлқы?\n\n_Мысалы: ашық, ізденімпаз_"},
            {"key": "activities",   "q": "🏆 Жетістіктері?\n\n_Жоқ болса «жоқ»_"},
            {"key": "purpose",      "q": "📋 Мінездеме мақсаты?\n\n_Мысалы: психологқа, талап ету орны бойынша_"},
        ],
        "kg_parent_letter": [
            {"key": "student_name", "q": "👤 Баланың аты және тобы?"},
            {"key": "topic",        "q": "📋 Хат тақырыбы?\n\n_Мысалы: бейімделу, мінез-құлық, жетістіктер_"},
            {"key": "details",      "q": "📝 Хатта не айту керек?\n\n_Мысалы: бала белсенді болды, үйде өлең қайталауды сұраймыз_"},
        ],
        "kg_absence_cert": [
            {"key": "student_name",  "q": "👤 Баланың аты және тобы?"},
            {"key": "absence_dates", "q": "📅 Болмаған күндер?\n\n_Мысалы: 14-16 қаңтар 2027_"},
            {"key": "reason",        "q": "❓ Себебі?\n\n_Мысалы: ауырды (анықтама бар)_"},
        ],
        "kg_vacation_request": [
            {"key": "vacation_type", "q": "🏖 Демалыс түрін таңдаңыз:\n\n1 — Жыл сайынғы еңбек демалысы\n2 — Жалақысыз демалыс\n\n_Мысалы: 1_"},
            {"key": "dates",         "q": "📅 Күндері?\n\n_Мысалы: 01.07.2027-ден 25.08.2027-ге дейін_"},
        ],
        "kg_explanation": [
            {"key": "absence_date", "q": "📅 Болмаған күн?"},
            {"key": "reason",       "q": "❓ Себебі?\n\n_Мысалы: ауырды (анықтама бар)_"},
            {"key": "documents",    "q": "📎 Растайтын құжаттар?\n\n_Жоқ болса «жоқ»_"},
        ],
        "kg_announcement": [
            {"key": "event",    "q": "📢 Іс-шара?\n\n_Мысалы: мереке, ата-аналар жиналысы_"},
            {"key": "datetime", "q": "📅 Күні мен уақыты?"},
            {"key": "location", "q": "📍 Орны?"},
        ],

        # ── ЖАЛПЫ ҚҰЖАТТАР (мектеп пен балабақшаға ортақ) ──
        "parent_work_plan": [
            {"key": "period", "q": "📅 Қандай кезеңге жоспар?"},
            {"key": "group",  "q": "🏷 Сынып/топ?"},
            {"key": "topics", "q": "📋 Айлар бойынша жиналыс тақырыптары?\n\n_Немесе «автоматты»_"},
        ],
        "upbringing_plan": [
            {"key": "period",     "q": "📅 Қандай кезеңге жоспар?"},
            {"key": "group",      "q": "🏷 Сынып/топ?"},
            {"key": "directions", "q": "📋 Жұмыс бағыттары?\n\n_Немесе «автоматты»_"},
        ],
        "parent_meeting_protocol": [
            {"key": "date",      "q": "📅 Жиналыс күні?"},
            {"key": "topic",     "q": "📋 Күн тәртібі?"},
            {"key": "attendees", "q": "👥 Қанша адам қатысты?"},
            {"key": "theses",    "q": "🗣 Сөйлеушілер не туралы айтты?\n\n_Немесе «автоматты»_"},
            {"key": "decision",  "q": "✅ Жиналыстың қорытынды шешімі?"},
        ],
        "individual_work_plan": [
            {"key": "student_name", "q": "👤 Баланың аты-жөні және сынып/тобы?"},
            {"key": "problem",      "q": "❓ Қандай мәселе бар?"},
            {"key": "period",       "q": "📅 Қандай кезеңге жоспар?"},
            {"key": "frequency",    "q": "⏰ Сабақтардың жиілігі?"},
        ],
        "housing_survey_act": [
            {"key": "student_name", "q": "👤 Баланың аты-жөні және сынып/тобы?"},
            {"key": "visit_date",   "q": "📅 Тексеру күні?"},
            {"key": "commission",   "q": "👥 Комиссия құрамы?"},
            {"key": "family",       "q": "👨‍👩‍👧 Отбасы құрамы?"},
            {"key": "conditions",   "q": "🏠 Тұрғын үй жағдайы?\n\n_Немесе «автоматты»_"},
        ],
        "school_holiday_script": [
            {"key": "theme",  "q": "🎄 Қандай мереке?\n\n_Мысалы: Жаңа жыл, Наурыз_"},
            {"key": "group",  "q": "🏷 Қай сыныпқа?\n\n_Мысалы: 5А_"},
            {"key": "date",   "q": "📅 Өтетін күні?\n\n_Білмесеңіз, «жоқ» деп жазыңыз_"},
            {"key": "roles",  "q": "🎬 Жүргізушілер мен қатысушылар?\n\n_Немесе «автоматты»_"},
        ],
    },
    "en": {
        "lesson_plan": [
            {"key": "subject_class", "q": "📚 Subject and class?\n\n_Example: Mathematics, Grade 7A_"},
            {"key": "topic",         "q": "📖 Lesson topic?"},
            {"key": "duration",      "q": "⏱ Duration?\n\n_Example: 45 minutes_"},
            {"key": "goals",         "q": "🎯 Learning objectives?\n\n_Or write «automatic»_"},
        ],
        "vacation_request": [
            {"key": "vacation_type", "q": "🏖 Type of leave?\n\n1️⃣ Annual leave\n2️⃣ Unpaid leave\n3️⃣ Study leave"},
            {"key": "dates",         "q": "📅 Dates?\n\n_Example: from 01.07.2027 to 25.08.2027_"},
        ],
        "explanation": [
            {"key": "absence_date", "q": "📅 Date of absence?\n\n_Example: January 15, 2027_"},
            {"key": "reason",       "q": "❓ Reason?\n\n_Example: illness, transport delay_"},
            {"key": "documents",    "q": "📎 Supporting documents?\n\n_If none — write «none»_"},
        ],
        "announcement": [
            {"key": "event",    "q": "📢 Event?\n\n_Example: parent meeting, olympiad_"},
            {"key": "datetime", "q": "📅 Date and time?\n\n_Example: November 20, 6:00 PM_"},
            {"key": "location", "q": "📍 Location?\n\n_Example: room 205, assembly hall_"},
        ],
    }
}

DOC_NAMES = {
    "ru": {
        "lesson_plan": "Краткосрочный план (КСП)",
        "calendar_plan": "Календарно-тематический план (КТП)",
        "lesson_summary": "Конспект урока",
        "monthly_report": "Отчёт учителя",
        "control_analysis": "Анализ контрольной работы",
        "sor_soch": "СОР / СОЧ",
        "sor_soch_analysis": "Анализ СОР / СОЧ",
        "characteristic": "Характеристика ученика",
        "absence_cert": "Справка об отсутствии",
        "discipline_act": "Акт о нарушении дисциплины",
        "gratitude_letter": "Благодарственное письмо",
        "parent_letter": "Письмо родителям",
        "vacation_request": "Заявление на отпуск",
        "explanation": "Объяснительная записка",
        "announcement": "Объявление",
        # садик
        "kg_thematic_plan": "Тематический план занятий",
        "kg_activity_summary": "Технологическая карта ОУД",
        "kg_individual_development_card": "Индивидуальная карта развития ребенка",
        "kindergarten_cycle_schedule": "Циклограмма",
        "development_monitoring": "Мониторинг развития",
        "kg_perspective_plan": "Перспективный план работы",
        "kg_matinee_script": "Сценарий утренника",
        "kg_monthly_report": "Отчёт воспитателя",
        "kg_monitoring": "Мониторинг развития",
        "kg_child_characteristic": "Характеристика воспитанника",
        "kg_parent_letter": "Письмо родителям",
        "kg_absence_cert": "Справка об отсутствии ребёнка",
        "kg_vacation_request": "Заявление на отпуск",
        "kg_explanation": "Объяснительная записка",
        "kg_announcement": "Объявление для родителей",
        # общие
        "parent_work_plan": "План работы с родителями",
        "upbringing_plan": "План воспитательной работы",
        "parent_meeting_protocol": "Протокол родительского собрания",
        "individual_work_plan": "Индивидуальный план работы",
        "housing_survey_act": "Акт обследования жилищно-бытовых условий",
        "school_holiday_script": "Сценарий праздника для класса",
    },
    "kz": {
        "lesson_plan": "Қысқамерзімді жоспар (ҚМЖ)",
        "calendar_plan": "Күнтізбелік-тақырыптық жоспар (КТЖ)",
        "lesson_summary": "Сабақ конспектісі",
        "monthly_report": "Мұғалім есебі",
        "control_analysis": "Бақылау жұмысын талдау",
        "sor_soch": "БЖБ / ТЖБ",
        "sor_soch_analysis": "БЖБ / ТЖБ талдауы",
        "characteristic": "Оқушы мінездемесі",
        "absence_cert": "Болмағаны туралы анықтама",
        "discipline_act": "Тәртіп бұзу актісі",
        "gratitude_letter": "Алғыс хат",
        "parent_letter": "Ата-аналарға хат",
        "vacation_request": "Демалыс өтініші",
        "explanation": "Түсініктеме хат",
        "announcement": "Хабарландыру",
        # балабақша
        "kg_thematic_plan": "Тақырыптық жоспар",
        "kg_activity_summary": "ҰОҚ технологиялық картасы",
        "kg_individual_development_card": "Баланың жеке даму картасы",
        "kindergarten_cycle_schedule": "Циклограмма",
        "development_monitoring": "Даму мониторингі",
        "kg_perspective_plan": "Перспективалық жұмыс жоспары",
        "kg_matinee_script": "Мереке сценарийі",
        "kg_monthly_report": "Тәрбиеші есебі",
        "kg_monitoring": "Даму мониторингі",
        "kg_child_characteristic": "Тәрбиеленуші мінездемесі",
        "kg_parent_letter": "Ата-аналарға хат",
        "kg_absence_cert": "Баланың болмағаны туралы анықтама",
        "kg_vacation_request": "Демалыс өтініші",
        "kg_explanation": "Түсініктеме хат",
        "kg_announcement": "Ата-аналарға хабарландыру",
        # ортақ
        "parent_work_plan": "Ата-аналармен жұмыс жоспары",
        "upbringing_plan": "Тәрбие жұмысының жоспары",
        "parent_meeting_protocol": "Ата-аналар жиналысының хаттамасы",
        "individual_work_plan": "Жеке жұмыс жоспары",
        "housing_survey_act": "Тұрмыстық жағдайды тексеру актісі",
        "school_holiday_script": "Сыныпқа арналған мереке сценарийі",
    },
    "en": {
        "lesson_plan": "Lesson Plan",
        "calendar_plan": "Calendar-Thematic Plan",
        "lesson_summary": "Lesson Summary",
        "monthly_report": "Teacher Report",
        "control_analysis": "Test Analysis",
        "sor_soch": "Summative Assessment",
        "sor_soch_analysis": "Summative Assessment Analysis",
        "characteristic": "Student Reference",
        "absence_cert": "Absence Certificate",
        "discipline_act": "Disciplinary Act",
        "gratitude_letter": "Gratitude Letter",
        "parent_letter": "Letter to Parents",
        "vacation_request": "Leave Application",
        "explanation": "Explanatory Note",
        "announcement": "Announcement",
        "kg_thematic_plan": "Thematic Activity Plan",
        "kg_activity_summary": "Activity Technological Map",
        "kg_individual_development_card": "Child Individual Development Card",
        "kindergarten_cycle_schedule": "Weekly Cyclogram",
        "kg_perspective_plan": "Monthly Perspective Plan",
        "kg_matinee_script": "Matinee Script",
        "kg_monthly_report": "Kindergarten Teacher Report",
        "kg_monitoring": "Development Monitoring",
        "kg_child_characteristic": "Child Reference",
        "kg_parent_letter": "Letter to Parents",
        "kg_absence_cert": "Child Absence Certificate",
        "kg_vacation_request": "Leave Application",
        "kg_explanation": "Explanatory Note",
        "kg_announcement": "Announcement for Parents",
        "parent_work_plan": "Parent Engagement Plan",
        "upbringing_plan": "Upbringing Work Plan",
        "parent_meeting_protocol": "Parent Meeting Protocol",
        "individual_work_plan": "Individual Work Plan",
        "housing_survey_act": "Living Conditions Survey Act",
        "school_holiday_script": "Class Holiday Script",
        "development_monitoring": "Development Monitoring",
    }
}

register_titles(DOC_NAMES)

# Категории документов учителя (школа)
CAT_DOCS = {
    "planning": ["lesson_plan", "calendar_plan", "lesson_summary", "school_holiday_script"],
    "reports":  ["monthly_report", "control_analysis", "sor_soch", "sor_soch_analysis"],
    "students": ["characteristic", "absence_cert", "discipline_act", "gratitude_letter", "parent_letter"],
    "personal": ["vacation_request", "explanation", "announcement"],
}

# Категории документов садика (полностью отдельный набор — НЕ школьные типы)
CAT_DOCS_KG = {
    "kg_planning": ["kg_thematic_plan", "kg_activity_summary", "kindergarten_cycle_schedule", "kg_perspective_plan", "kg_matinee_script"],
    "kg_reports":  ["kg_monthly_report"],
    "kg_children": ["kg_child_characteristic", "kg_parent_letter", "kg_absence_cert", "kg_individual_development_card"],
    "kg_personal": ["kg_vacation_request", "kg_explanation", "kg_announcement"],
}

# Документы, общие для школы и садика — показываются В ОБЕИХ ролях в отдельной категории.
# Каждый тип определён ОДИН раз (без kg_-префикса): нужная терминология (ученик/класс
# или воспитанник/группа) подставляется автоматически системным промптом по роли —
# см. rag_base.get_system_prompt (COMMON_DOC_RULES добавляется в обе ветки).
CAT_DOCS_COMMON = {
    "common": [
        "parent_work_plan", "upbringing_plan", "parent_meeting_protocol",
        "individual_work_plan", "housing_survey_act",
    ],
}

# Объединённый словарь категорий — используется при поиске документов по категории,
# независимо от роли (роль определяет только какое меню категорий показать)
CAT_DOCS_ALL = {**CAT_DOCS, **CAT_DOCS_KG, **CAT_DOCS_COMMON}

FIRST_DOC_OPTIONAL_QUESTION_KEYS = {
    "lesson_plan": {"goals"},
    "kindergarten_cycle_schedule": {"events"},
    "characteristic": {"activities", "purpose"},
    "kg_child_characteristic": {"activities", "purpose"},
}


def limit_first_document_questions(doc_type, questions, is_first_document):
    """Keep the first-document path to three questions, deferring extra details."""
    if not is_first_document:
        return questions
    optional_keys = FIRST_DOC_OPTIONAL_QUESTION_KEYS.get(doc_type, set())
    trimmed = [question for question in questions if question.get("key") not in optional_keys]
    return trimmed[:3]

# Типы документов, для которых предлагается выбор ребёнка/ученика из базы
STUDENT_LINKED_DOC_TYPES = [
    "characteristic", "absence_cert", "discipline_act", "gratitude_letter", "parent_letter",
    "kg_child_characteristic", "kg_parent_letter", "kg_absence_cert",
    "individual_work_plan", "housing_survey_act",
    # Индивидуальная карта развития — тоже про одного конкретного ребёнка (не про
    # всю группу, в отличие от development_monitoring), поэтому тоже должна давать
    # выбор из базы воспитанников.
    "kg_individual_development_card",
]

# Отдельный, минимальный сценарий для циклограммы сада. Остальные документы
# пока продолжают использовать существующий реестр вопросов без изменений.
KINDERGARTEN_CYCLE_SCHEDULE = "kindergarten_cycle_schedule"
DEVELOPMENT_MONITORING = "development_monitoring"
CYCLE_REQUIRED_FIELDS = {
    "group": "группа",
    "period": "неделя или даты",
    "week_topic": "тема недели",
}


def validate_cycle_schedule_answers(answers: dict) -> list[str]:
    """Возвращает названия обязательных незаполненных полей циклограммы."""
    return [label for key, label in CYCLE_REQUIRED_FIELDS.items() if not str(answers.get(key, "")).strip()]

# Красивые разделители для дизайна
DIVIDER = "─" * 20

def _build_profile_context(user: dict, lang: str) -> str:
    """Собирает весь профиль пользователя для автоподстановки в промпт."""
    role = user.get("role", "teacher")
    if role == "kindergarten":
        lines = [
            "ПРОФИЛЬ ВОСПИТАТЕЛЯ (используй автоматически):",
            f"- ФИО: {user.get('name') or '[не указано]'}",
            f"- Детский сад: {user.get('school') or '[не указано]'}",
            f"- Возрастная группа: {user.get('age_group') or '[не указано]'}",
            f"- Должность: {user.get('position') or 'воспитатель'}",
            f"- Заведующая: {user.get('director') or '[не указано]'}",
        ]
    else:
        is_ct = "Да" if user.get("is_class_teacher") else "Нет"
        lines = [
            "ПРОФИЛЬ УЧИТЕЛЯ (используй автоматически):",
            f"- ФИО: {user.get('name') or '[не указано]'}",
            f"- Школа: {user.get('school') or '[не указано]'}",
            f"- Должность: {user.get('position') or 'учитель'}",
            f"- Предмет: {user.get('subject') or '[не указано]'}",
            f"- Классы: {user.get('classes') or '[не указано]'}",
            f"- Классный руководитель: {is_ct}",
            f"- Директор: {user.get('director') or '[не указано]'}",
        ]
    return "\n".join(lines)

def _progress_bar(current, total):
    filled = "█" * current
    empty  = "░" * (total - current)
    return f"{filled}{empty} {current}/{total}"

def _doc_lang_name(doc_lang):
    return {"ru": "🇷🇺 Русский", "kz": "🇰🇿 Қазақша", "en": "🇬🇧 English"}.get(doc_lang, doc_lang)


def _monitoring_data_prompt(lang):
    messages = {
        "ru": (
            "📊 Есть свои наблюдения по ребёнку?\n\n"
            "• «Отправить наблюдения» — напишете 5 коротких строк (физическое развитие, общение, "
            "познавательное, творчество, социально-эмоциональное), и я заполню карту.\n"
            "• «Сделать пустой бланк» — получите готовую карту по форме и заполните от руки."
        ),
        "kz": (
            "📊 Бала бойынша өз бақылауларыңыз бар ма?\n\n"
            "• «Бақылауларды жіберу» — 5 қысқа жол жазасыз (физикалық даму, қарым-қатынас, "
            "танымдық, шығармашылық, әлеуметтік-эмоциялық), мен картаны толтырамын.\n"
            "• «Бос бланк жасау» — үлгі бойынша дайын картаны аласыз да, қолмен толтырасыз."
        ),
        "en": (
            "Do you have real observations for the child? Send 5 lines in this order: "
            "physical qualities, communication skills, cognitive and intellectual skills, "
            "creative and research skills, social-emotional skills. "
            "Each line must contain 4 values separated by |: initial (Oct–Dec) | intermediate (Feb–Apr) | "
            "final (Jun–Aug) | level I/II/III.\n"
            "You may add the child's name, birth year, age, and group on separate lines, for example “Name: ...”. "
            "Leave unknown fields blank."
        ),
    }
    labels = {
        "ru": ("Отправить наблюдения", "Сделать пустой бланк", "Отмена"),
        "kz": ("Бақылауларды жіберу", "Бос бланк жасау", "Бас тарту"),
        "en": ("Send observations", "Create blank form", "Cancel"),
    }
    text = messages.get(lang, messages["ru"])
    yes_label, blank_label, cancel_label = labels.get(lang, labels["ru"])
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton(yes_label, callback_data="doc_monitoring_data_yes")],
        [InlineKeyboardButton(blank_label, callback_data="doc_monitoring_data_no")],
        [InlineKeyboardButton(cancel_label, callback_data="doc_cancel")],
    ])
    return text, keyboard


def _monitoring_data_input_prompt(lang):
    """Экран ввода наблюдений: понятный пример и без повторной кнопки «Отправить»."""
    text = {
        "ru": (
            "✍️ Напишите одним сообщением 5 строк — по одной на каждую область:\n\n"
            "1. Физическое развитие\n2. Общение\n3. Познавательное развитие\n"
            "4. Творчество\n5. Социально-эмоциональное развитие\n\n"
            "Пример:\n"
            "Данияр К.\n"
            "бегает и прыгает на двух ногах\n"
            "говорит предложениями, задаёт вопросы\n"
            "считает до 5, знает основные цвета\n"
            "с интересом рисует и лепит\n"
            "играет с детьми, делится игрушками\n\n"
            "Первую строку с именем можно не писать. Если ведёте мониторинг по периодам, "
            "в строке можно указать 4 значения через |: первичный | промежуточный | итоговый | уровень."
        ),
        "kz": (
            "✍️ Бір хабарламамен 5 жол жазыңыз — әр салаға бір жолдан:\n\n"
            "1. Физикалық даму\n2. Қарым-қатынас\n3. Танымдық даму\n"
            "4. Шығармашылық\n5. Әлеуметтік-эмоциялық даму\n\n"
            "Мысалы:\n"
            "Данияр К.\n"
            "жүгіреді, екі аяқпен секіреді\n"
            "сөйлеммен сөйлейді, сұрақ қояды\n"
            "5-ке дейін санайды, түстерді біледі\n"
            "қызығып сурет салады, мүсіндейді\n"
            "балалармен ойнайды, ойыншықпен бөліседі\n\n"
            "Аты-жөні жазылған бірінші жолды жазбауға болады. Кезеңдер бойынша жүргізсеңіз, "
            "жолда | арқылы 4 мән көрсетуге болады: бастапқы | аралық | қорытынды | деңгей."
        ),
    }.get(lang) or "✍️ Send 5 lines in one message, one per area: physical, communication, cognitive, creative, social-emotional."
    labels = {"ru": ("Сделать пустой бланк", "Отмена"), "kz": ("Бос бланк жасау", "Бас тарту")}.get(lang, ("Create blank form", "Cancel"))
    return text, InlineKeyboardMarkup([
        [InlineKeyboardButton(labels[0], callback_data="doc_monitoring_data_no")],
        [InlineKeyboardButton(labels[1], callback_data="doc_cancel")],
    ])


def _parse_monitoring_submission(text):
    field_labels = {
        "child_name": {"фио", "фио ребёнка", "фио ребенка", "аты-жөні", "баланың аты-жөні", "name"},
        "birth_year": {"год рождения", "туған жылы", "birth year"},
        "age": {"возраст", "баланың жасы", "age"},
        "group": {"группа", "тобы", "group"},
    }
    label_to_key = {label: key for key, labels in field_labels.items() for label in labels}
    answers = {}
    rows = []
    plain = []
    for line in text.splitlines():
        if ":" in line:
            label, value = line.split(":", 1)
            key = label_to_key.get(label.strip().lower().replace("ё", "е"))
            if key and value.strip():
                answers[key] = value.strip()
                continue
        cells = [cell.strip() for cell in line.split("|")]
        if line.count("|") >= 3:
            if ":" in cells[0]:
                cells[0] = cells[0].split(":", 1)[1].strip()
            rows.append(cells[:4])
        elif line.strip():
            plain.append(line.strip().lstrip("-•–—0123456789.) ").strip())
    # Простой формат для телефона: 5 строк обычным текстом, по одной на область
    # (без «|»). Текст становится первичным наблюдением, остальные колонки пустые.
    plain = [p for p in plain if p]
    if not rows and len(plain) in (5, 6):
        if len(plain) == 6:
            answers.setdefault("child_name", plain[0])
            plain = plain[1:]
        rows = [[p, "", "", ""] for p in plain]
    answers["rows"] = rows
    return answers


def _pop_concierge_prefill(context, allowed_keys=None) -> dict:
    """Забирает данные, которые ИИ-агент concierge извлёк из свободного сообщения
    пользователя (например «КСП по математике для 7 класса» → subject_class).
    Единая точка входа: используется во всех местах, где обычно подставляются
    данные профиля, и всегда применяется ПОСЛЕ них — конкретное сообщение важнее
    общих данных профиля. `allowed_keys`, если задан, отфильтровывает мусор —
    подставляются только ключи, реально относящиеся к текущему типу документа.
    Всегда `pop`-ается (а не читается), чтобы не просочиться в следующий, не
    связанный с этим сообщением документ."""
    prefill = context.user_data.pop("concierge_prefill", None) or {}
    if not allowed_keys:
        return dict(prefill)
    return {k: v for k, v in prefill.items() if k in allowed_keys and v}



# Модели генерации. Можно поменять переменными на Railway без правки кода.
GEN_MODEL = os.getenv("DOCURA_GEN_MODEL", "claude-sonnet-4-6")
EVAL_MODEL = os.getenv("DOCURA_EVAL_MODEL", "claude-haiku-4-5")
# Второй проход генерации только для действительно слабых документов: при пороге 85
# почти каждый документ (особенно казахский) генерировался дважды — +40–90 с и x2 к цене.
IMPROVE_BELOW = int(os.getenv("DOCURA_IMPROVE_BELOW", "70"))
GEN_MAX_TOKENS = int(os.getenv("DOCURA_GEN_MAX_TOKENS", "6000"))


def profile_missing(user: dict | None) -> bool:
    """Нет ФИО, организации или руководителя — в документе будут пустые строки."""
    user = user or {}
    return any(not str(user.get(k) or "").strip() or str(user.get(k)).strip().lower() == "none"
               for k in ("name", "school", "director"))


async def cycle_grid_from_ai(client, answers: dict, user: dict, lang: str) -> dict | None:
    """План циклограммы по форме приказа №130 (23 строки × 5 дней) от ИИ. None — если ответ не разобрать."""
    from handlers import cycle_form
    known = {k: v for k, v in (answers or {}).items() if v not in (None, "", "None")}
    known["period"] = cycle_form.period_text(known.get("period") or "")
    group = cycle_form.clean_group(known.get("group") or (user or {}).get("age_group") or "", lang)
    age = cycle_form.age_text(known.get("age"), lang)
    if age and not cycle_form.age_text(group, lang):
        group = f"{group}, {age}"
    prompt = cycle_form.build_prompt(known, group, lang)
    msg = await client.messages.create(model=GEN_MODEL, max_tokens=8000, messages=[{"role": "user", "content": prompt}])
    raw = msg.content[0].text if msg.content else ""
    return cycle_form.polish(cycle_form.parse_ai(raw), known.get("period") or "", lang)


def cycle_grid_text(grid: dict, lang: str) -> str:
    """Текстовая версия циклограммы — для истории документов."""
    from handlers import cycle_form
    return cycle_form.plan_text(grid, lang)

class DocumentHandler:
    def __init__(self, db: Database, api_key: str):
        self.db      = db
        self.api_key = api_key

    async def callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        query   = update.callback_query
        await query.answer()
        data    = query.data
        user_id = update.effective_user.id
        user    = await self.db.get_user(user_id)
        lang    = user.get("lang", "ru") if user else "ru"

        if data == "doc_rate":
            await query.edit_message_text(
                "Как вам документ?" if lang == "ru" else "Құжат қалай болды?",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("⭐ Отлично" if lang == "ru" else "⭐ Өте жақсы", callback_data="rating_good")],
                    [InlineKeyboardButton("👌 Нормально" if lang == "ru" else "👌 Қалыпты", callback_data="rating_ok")],
                    [InlineKeyboardButton("👎 Нужно лучше" if lang == "ru" else "👎 Жақсарту керек", callback_data="rating_bad")],
                ]),
            )
            return

        if data in {"rating_good", "rating_ok", "rating_bad"}:
            rating = {"rating_good": 3, "rating_ok": 2, "rating_bad": 1}[data]
            doc_type = context.user_data.get("rating_doc_type", "")
            document_id = context.user_data.get("rating_doc_id")
            async with aiosqlite.connect(self.db.db_path) as database:
                await database.execute("UPDATE analytics SET rating=? WHERE id=(SELECT id FROM analytics WHERE teacher_id=? AND doc_type=? ORDER BY id DESC LIMIT 1)", (rating, user_id, doc_type))
                await database.commit()
            if document_id:
                feedback = {3: "excellent", 2: "normal", 1: "needs_improvement"}[rating]
                await self.db.update_document_feedback(document_id, feedback)
            if data == "rating_bad":
                document = await self.db.get_document(document_id) if document_id else None
                content = (document or {}).get("content", "")[:500]
                await context.bot.send_message(
                    chat_id=6561112046,
                    text=(f"👎 Плохая оценка от {user_id} {user.get('name', '')}\n"
                          f"Документ: {(document or {}).get('doc_name', doc_type)}\n"
                          f"Содержимое: {content}")
                )
                await query.edit_message_text("Спасибо, передали команде." if lang == "ru" else "Рақмет, командаға жіберілді.")
            else:
                await query.edit_message_text("Спасибо за оценку!" if lang == "ru" else "Бағаңызға рақмет!")
                await self._show_referral_after_first_rating(query, user, lang)
            return

        # ── Отмена генерации ──
        if data == "doc_cancel":
            context.user_data.clear()
            from handlers.main_menu import MainMenuHandler
            await query.edit_message_text(
                "❌ Отменено." if lang == "ru" else "❌ Болдырылмады."
            )
            await MainMenuHandler(self.db)._send_main_menu(
                query.message.chat_id, context, user_id, lang
            )
            return

        if data == "doc_prev_question":
            idx = context.user_data.get("q_index", 0)
            if idx > 0:
                qs = context.user_data.get("questions", [])
                prev_idx = idx - 1
                prev_key = qs[prev_idx]["key"] if prev_idx < len(qs) else None
                if prev_key and prev_key in context.user_data.get("doc_answers", {}):
                    del context.user_data["doc_answers"][prev_key]
                doc_lang = context.user_data.get("doc_lang", lang)
                doc_type = context.user_data.get("doc_type", "")
                doc_name = DOC_NAMES.get(doc_lang, DOC_NAMES["ru"]).get(doc_type, "")
                await self._ask_question(query.message, context, lang, prev_idx, edit=True, query=query, doc_name=doc_name)
            return

        if data == "doc_template":
            if not user or user.get("role") != "kindergarten":
                await query.edit_message_text(
                    "📄 Загрузка образцов доступна только воспитателям детского сада."
                    if lang == "ru" else
                    "📄 Үлгі жүктеу тек балабақша тәрбиешілеріне қолжетімді."
                )
                return
            labels = ("Циклограмма", "Мониторинг развития", "Отмена") if lang == "ru" else ("Циклограмма", "Даму мониторингі", "Бас тарту")
            await query.edit_message_text(
                "Для какого документа загружаешь образец?" if lang == "ru" else "Үлгіні қай құжат үшін жүктейсіз?",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton(labels[0], callback_data="doc_template_kindergarten_cycle_schedule")],
                    [InlineKeyboardButton(labels[1], callback_data="doc_template_development_monitoring")],
                    [InlineKeyboardButton(labels[2], callback_data="doc_cancel")],
                ])
            )
            return
        if data in {"doc_template_word", "doc_template_photo", "doc_template_text"}:
            mode = data.rsplit("_", 1)[-1]
            context.user_data["step"] = f"template_{mode}"
            prompt = {
                "word": "Отправьте Word-файл .docx, который принимает ваш методист",
                "photo": "Отправьте фото документа — я распознаю его текст.",
                "text": "Вставьте текст документа одним сообщением.",
            }[mode] if lang == "ru" else {
                "word": "Әдіскер қабылдайтын Word .docx файлын жіберіңіз",
                "photo": "Құжаттың суретін жіберіңіз — мәтінін танимын.",
                "text": "Құжат мәтінін бір хабарламада жіберіңіз.",
            }[mode]
            await query.edit_message_text(prompt, reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Отмена" if lang == "ru" else "Бас тарту", callback_data="doc_cancel")]]))
            return
        if data.startswith("doc_template_"):
            template_type = data[len("doc_template_"):]
            if template_type in {KINDERGARTEN_CYCLE_SCHEDULE, DEVELOPMENT_MONITORING}:
                if not user or user.get("role") != "kindergarten":
                    await query.edit_message_text(
                        "📄 Загрузка образцов доступна только воспитателям детского сада."
                        if lang == "ru" else
                        "📄 Үлгі жүктеу тек балабақша тәрбиешілеріне қолжетімді."
                    )
                    return
                context.user_data["template_doc_type"] = template_type
                await query.edit_message_text(
                    "Как хотите добавить образец?" if lang == "ru" else "Үлгіні қалай қосқыңыз келеді?",
                    reply_markup=InlineKeyboardMarkup([
                        [InlineKeyboardButton("📄 Word файл .docx" if lang == "ru" else "📄 Word файл .docx", callback_data="doc_template_word")],
                        [InlineKeyboardButton("📸 Фото документа" if lang == "ru" else "📸 Құжат суреті", callback_data="doc_template_photo")],
                        [InlineKeyboardButton("✍️ Вставить текст" if lang == "ru" else "✍️ Мәтінді енгізу", callback_data="doc_template_text")],
                    ])
                )
                return
        if data == "doc_template_personal":
            pending = context.user_data.get("template_pending")
            if pending:
                await self.db.save_user_template(user_id, pending["doc_type"], pending["path"], pending["name"], lang, pending["metadata"])
                context.user_data.clear()
                await query.edit_message_text(
                    "Образец сохранен. Точное повторение оформления будет доступно после проверки шаблона" if lang == "ru" else "Үлгі сақталды. Безендіруді дәл қайталау үлгі тексерілгеннен кейін қолжетімді болады"
                )
            return
        if data == "doc_template_org":
            await query.edit_message_text("Пока общий шаблон может добавить только администратор организации" if lang == "ru" else "Әзірге ортақ үлгіні тек ұйым әкімшісі қоса алады")
            return
        if data.startswith("doc_template_delete_") and data != "doc_template_delete_confirm":
            dtype = data[len("doc_template_delete_"):]
            context.user_data["delete_template_type"] = dtype
            await query.edit_message_text(
                "Удалить личный образец?" if lang == "ru" else "Жеке үлгіні жою керек пе?",
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Да, удалить" if lang == "ru" else "Иә, жою", callback_data="doc_template_delete_confirm")], [InlineKeyboardButton("Отмена" if lang == "ru" else "Бас тарту", callback_data="doc_cancel")]])
            )
            return
        if data == "doc_template_delete_confirm":
            path = await self.db.delete_user_template(user_id, context.user_data.get("delete_template_type", ""))
            if path and os.path.exists(path): os.remove(path)
            context.user_data.clear()
            await query.edit_message_text("Личный образец удален" if lang == "ru" else "Жеке үлгі жойылды")
            return
        if data == "doc_template_manage":
            kb = []
            for dtype, ru, kz in [(KINDERGARTEN_CYCLE_SCHEDULE, "Удалить мой образец циклограммы", "Циклограмма үлгісін жою"), (DEVELOPMENT_MONITORING, "Удалить мой образец мониторинга", "Мониторинг үлгісін жою")]:
                if await self.db.get_user_template(user_id, dtype):
                    kb.append([InlineKeyboardButton(ru if lang == "ru" else kz, callback_data=f"doc_template_delete_{dtype}")])
            kb.append([InlineKeyboardButton("Отмена" if lang == "ru" else "Бас тарту", callback_data="doc_cancel")])
            await query.edit_message_text("Личные образцы" if lang == "ru" else "Жеке үлгілер", reply_markup=InlineKeyboardMarkup(kb))
            return
        if data == "doc_monitoring_data_yes":
            context.user_data["step"] = "monitoring_data"
            prompt, keyboard = _monitoring_data_input_prompt(lang)
            await query.edit_message_text(prompt, reply_markup=keyboard)
            return
        if data == "doc_monitoring_data_no":
            context.user_data["doc_answers"]["rows"] = []
            context.user_data["doc_answers"]["children"] = "пустой"
            context.user_data["step"] = None
            await self._generate_monitoring(query.message, context, lang)
            return

        # ── Выбор языка документа ──
        if data.startswith("doc_lang_") and data != "doc_lang_confirm":
            parts = data.split("_")
            doc_lang = parts[2] if len(parts) > 2 and parts[2] in ("ru", "kz", "en") else lang
            context.user_data["doc_lang"] = doc_lang
            doc_type = context.user_data.get("doc_type", "")
            if doc_type == KINDERGARTEN_CYCLE_SCHEDULE:
                await self._start_cycle_schedule(query, context, user, lang)
                return
            if doc_type in {DEVELOPMENT_MONITORING, "kg_individual_development_card", "kg_monitoring"}:
                await self._start_development_monitoring(query, context, user, lang)
                return
            qs = get_questions(doc_type, doc_lang, DOC_QUESTIONS, REGISTRY_QUESTIONS)
            if not qs:
                fallback_q = {
                    "ru": "✍️ Опишите подробно что нужно создать:",
                    "kz": "✍️ Не жасау керектігін сипаттаңыз:",
                    "en": "✍️ Describe what you need in detail:",
                }
                qs = [{"key": "description", "q": fallback_q.get(doc_lang, "✍️ Describe:")}]
            qs = limit_first_document_questions(
                doc_type,
                qs,
                bool(context.user_data.get("onboard_quick_start"))
                and (bool(context.user_data.get("demo_first")) or not (user or {}).get("free_used", 0)),
            )
            profile_values = {
                "age_group": user.get("age_group", ""), "group": user.get("age_group", ""),
                "subject_class": ", ".join(x for x in [user.get("subject", ""), user.get("classes", "")] if x),
            }
            answers = context.user_data.setdefault("doc_answers", {})
            for key, value in profile_values.items():
                if value and key in {q["key"] for q in qs}:
                    answers[key] = value
            # Данные из свободного сообщения агенту («сделай КСП по математике для 7 класса»)
            # важнее общих данных профиля — накладываем их поверх, только для полей
            # этого конкретного документа.
            q_keys = {q["key"] for q in qs}
            answers.update(_pop_concierge_prefill(context, allowed_keys=q_keys))
            context.user_data["questions"] = qs
            context.user_data["step"]      = "waiting_answer"
            doc_name = DOC_NAMES.get(doc_lang, DOC_NAMES["ru"]).get(doc_type, doc_type)
            await self._ask_question(query.message, context, lang, 0, edit=True, query=query, doc_name=doc_name)
            return

        if data == "doc_lang_confirm":
            doc_lang = context.user_data.get("doc_lang", lang)
            doc_type = context.user_data.get("doc_type", "")
            if doc_type == KINDERGARTEN_CYCLE_SCHEDULE:
                await self._start_cycle_schedule(query, context, user, lang)
                return
            if doc_type in {DEVELOPMENT_MONITORING, "kg_individual_development_card", "kg_monitoring"}:
                await self._start_development_monitoring(query, context, user, lang)
                return
            qs = get_questions(doc_type, doc_lang, DOC_QUESTIONS, REGISTRY_QUESTIONS)
            qs = limit_first_document_questions(
                doc_type,
                qs,
                bool(context.user_data.get("onboard_quick_start"))
                and (bool(context.user_data.get("demo_first")) or not (user or {}).get("free_used", 0)),
            )
            context.user_data["questions"] = qs or [{"key": "description", "q": "✍️ Опишите, что нужно создать:"}]
            context.user_data["step"] = "waiting_answer"
            await self._ask_question(query.message, context, lang, 0, edit=True, query=query, doc_name=DOC_NAMES.get(doc_lang, DOC_NAMES["ru"]).get(doc_type, doc_type))
            return

        if data == "doc_lang_change":
            await query.edit_message_text(
                "Выберите язык документа / Құжат тілін таңдаңыз / Choose document language",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("🇰🇿 Қазақша", callback_data="doc_lang_kz"), InlineKeyboardButton("🇷🇺 Русский", callback_data="doc_lang_ru")],
                    [InlineKeyboardButton("🇬🇧 English", callback_data="doc_lang_en")],
                ])
            )
            return

        # ── Категория документов (и школьная, и садиковская — cat_planning / cat_kg_planning и т.д.) ──
        if data.startswith("cat_"):
            cat = data[len("cat_"):]
            await self._show_doc_list(query, lang, cat, user)

        # ── Выбор конкретного документа ──
        elif data.startswith("doc_"):
            doc_type = data[4:]
            await self._start_doc(query, context, user_id, user, lang, doc_type)

        # ── Помощь с текстом ──
        elif data.startswith("ans_help_"):
            field = data[9:]
            context.user_data["help_field"] = field
            context.user_data["step"]       = "help_write"
            doc_type = context.user_data.get("doc_type", "")
            text = (
                "✍️ *Помощь с текстом*\n\nНапишите кратко, что хотите сказать — я оформлю официально:"
                if lang == "ru" else
                "✍️ *Мәтінге көмек*\n\nНе айтқыңыз келетінін қысқаша жазыңыз — ресми түрде рәсімдеймін:"
            )
            kb = [[InlineKeyboardButton(t(lang, "cancel"), callback_data="menu_main")]]
            await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(kb), parse_mode=ParseMode.MARKDOWN)

        # ── Выбрать ученика/воспитанника из базы ──
        elif data == "gen_retry":
            if not context.user_data.get("doc_type"):
                await query.edit_message_text(
                    "Данные документа потерялись после перезапуска. Начните заново: /new" if lang != "kz"
                    else "Құжат деректері жоғалды. Қайта бастаңыз: /new"
                )
                return
            try:
                await query.edit_message_reply_markup(reply_markup=None)
            except Exception:
                pass
            await self._generate(query.message, context, lang)

        elif data.startswith("gen_student_") and data not in {"gen_student_confirm", "gen_student_choose"}:
            student_id = int(data[12:])
            if student_id == 0:
                await self._use_student_data(query, context, user_id, user, lang, student_id)
            else:
                student = await self.db.get_student_for_teacher(student_id, user_id)
                if not student:
                    return
                grades = json.loads(student.get("grades", "{}"))
                grade_text = ", ".join(f"{name}: {grade}" for name, grade in grades.items()) or ("нет данных" if lang == "ru" else "дерек жоқ")
                context.user_data["selected_student_id"] = student_id
                text = (f"👤 *{student['name']}*\n🏷 {student['class_name']}\n📊 {grade_text}\n👪 {student.get('parents') or '—'}\n\nИспользовать данные {student['name']} для документа?" if lang == "ru" else
                        f"👤 *{student['name']}*\n🏷 {student['class_name']}\n📊 {grade_text}\n👪 {student.get('parents') or '—'}\n\nОсы деректерді құжатқа қолдану керек пе?")
                await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Да" if lang == "ru" else "Иә", callback_data="gen_student_confirm")], [InlineKeyboardButton("Выбрать другого" if lang == "ru" else "Басқасын таңдау", callback_data="gen_student_choose")]]), parse_mode=ParseMode.MARKDOWN)

        elif data == "gen_student_confirm":
            await self._use_student_data(query, context, user_id, user, lang, context.user_data.pop("selected_student_id", 0))

        elif data == "gen_student_choose":
            doc_type = context.user_data.get("doc_type", "")
            students = await self.db.get_students(user_id)
            await query.edit_message_text("Выберите ученика из базы:" if lang == "ru" else "Базадан оқушыны таңдаңыз:",
                                          reply_markup=self._student_picker(students, lang))

        elif data == "gen_retry":
            snap = context.user_data.pop("interrupted_generation", None)
            if not snap:
                await query.answer("Начните документ заново через меню" if lang == "ru" else "Құжатты мәзірден қайта бастаңыз", show_alert=True)
                return
            await query.answer()
            context.user_data["doc_type"] = snap.get("doc_type", "")
            context.user_data["doc_lang"] = snap.get("doc_lang", lang)
            context.user_data["doc_answers"] = snap.get("doc_answers", {})
            context.user_data["step"] = None
            await self._generate(query.message, context, lang)

        elif data.startswith("gen_stcls_"):
            students = await self.db.get_students(user_id)
            raw = data[len("gen_stcls_"):]
            classes = self._sorted_classes(students)
            cls = classes[int(raw)] if raw.isdigit() and int(raw) < len(classes) else None
            await query.edit_message_reply_markup(reply_markup=self._student_picker(students, lang, cls))

    @staticmethod
    def _sorted_classes(students):
        def key(c):
            m = re.match(r"\d+", c)
            return (int(m.group()) if m else 999, c)
        return sorted({st["class_name"] or "—" for st in students}, key=key)

    @staticmethod
    def _student_picker(students, lang, cls=None):
        """Выбор ученика. Раньше показывались только первые 8 — остальных выбрать было нельзя.
        Если учеников много, сначала выбирается класс, потом ученик."""
        manual = [InlineKeyboardButton("✍️ Ввести вручную" if lang == "ru" else "✍️ Қолмен енгізу", callback_data="gen_student_0")]
        classes = DocumentHandler._sorted_classes(students)
        rows = []
        if cls is None and len(students) > 10 and len(classes) > 1:
            for idx, c in enumerate(classes):
                n = sum(1 for st in students if (st["class_name"] or "—") == c)
                rows.append([InlineKeyboardButton(f"🏷 {c} · {n}", callback_data=f"gen_stcls_{idx}")])
            rows.append(manual)
            return InlineKeyboardMarkup(rows)
        shown = [st for st in students if cls is None or (st["class_name"] or "—") == cls]
        for st in shown[:40]:
            rows.append([InlineKeyboardButton(f"👤 {st['name']} ({st['class_name']})", callback_data=f"gen_student_{st['id']}")])
        if cls is not None and len(classes) > 1:
            rows.append([InlineKeyboardButton("← " + ("Назад к списку" if lang == "ru" else "Тізімге оралу"), callback_data="gen_stcls_all")])
        rows.append(manual)
        return InlineKeyboardMarkup(rows)

    async def _show_doc_list(self, query, lang, cat, user):
        role_cats = CAT_DOCS_KG if (user or {}).get("role") == "kindergarten" else CAT_DOCS
        if cat not in role_cats and cat != "common":
            from handlers.main_menu import MainMenuHandler
            await MainMenuHandler(self.db)._show_categories(query, lang, user or {})
            return
        docs  = CAT_DOCS_ALL.get(cat, [])
        names = DOC_NAMES.get(lang, DOC_NAMES["ru"])
        keyboard = [[InlineKeyboardButton(names.get(d, d), callback_data=f"doc_{d}")] for d in docs]
        if cat.startswith("kg_"):
            keyboard.append([InlineKeyboardButton("📄 Загрузить образец" if lang == "ru" else "📄 Үлгіні жүктеу", callback_data="doc_template")])
            keyboard.append([InlineKeyboardButton("Личные образцы" if lang == "ru" else "Жеке үлгілер", callback_data="doc_template_manage")])
        keyboard.append([InlineKeyboardButton(t(lang, "back"), callback_data="menu_create")])

        cat_name = t(lang, f"cat_{cat}")
        header = "📂 *{cat}*\n{div}\nВыберите тип документа:" if lang == "ru" else "📂 *{cat}*\n{div}\nҚұжат түрін таңдаңыз:"

        if not docs:
            # Защита от несуществующей/незаполненной категории — не показываем пустой экран молча
            empty_text = (
                "⚠️ Для этой категории пока нет документов." if lang == "ru"
                else "⚠️ Бұл санатта әзірге құжат жоқ."
            )
            await query.edit_message_text(
                empty_text,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton(t(lang, "back"), callback_data="menu_create")]])
            )
            return

        await query.edit_message_text(
            header.format(cat=cat_name, div=DIVIDER),
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode=ParseMode.MARKDOWN
        )

    async def _start_doc(self, query, context, user_id, user, lang, doc_type):
        user = user or {}
        role = user.get("role")
        role_cats = CAT_DOCS_KG if role == "kindergarten" else CAT_DOCS
        allowed_types = {doc for docs in role_cats.values() for doc in docs}
        allowed_types.update(doc for docs in CAT_DOCS_COMMON.values() for doc in docs)
        if not role or doc_type not in allowed_types:
            await query.edit_message_text(
                "Сначала выберите документ, подходящий вашей роли." if lang == "ru"
                else "Алдымен рөліңізге сәйкес құжатты таңдаңыз."
            )
            return
        await self.db.log_funnel_event(user_id, "doc_type_chosen", doc_type)
        subscribed = user.get("subscribed", 0)
        free_used  = user.get("free_used", 0)

        if not subscribed and free_used >= free_limit_for(user):
            try:
                await self.db.log_funnel_event(user_id, "paywall_shown", doc_type)
            except Exception:
                pass
            from handlers.profile import TIER_PRICES
            promo_available = not user.get("promo_used")

            if promo_available:
                text = (
                    f"🚫 *Бесплатные попытки закончились.*\n\n"
                    f"🔥 Месяц PRO с безлимитной генерацией — всего *{TIER_PRICES['pro_promo']} тг* "
                    f"(вместо {TIER_PRICES['pro']} тг)!\n"
                    f"Это разовое предложение, доступно один раз для нового пользователя.\n\n"
                    f"После оплаты пришлите чек — доступ откроется автоматически."
                ) if lang == "ru" else (
                    f"🚫 *Тегін әрекеттер аяқталды.*\n\n"
                    f"🔥 Шексіз PRO — небары *{TIER_PRICES['pro_promo']} тг* ({TIER_PRICES['pro']} тг орнына)!\n"
                    f"Бұл жаңа пайдаланушыға бір реттік ұсыныс.\n\n"
                    f"Төлемнен кейін чекті жіберіңіз — қолжетімділік автоматты ашылады."
                )
                keyboard = [
                    [InlineKeyboardButton(
                        f"🔥 Активировать PRO за {TIER_PRICES['pro_promo']} тг" if lang == "ru" else f"🔥 PRO-ды {TIER_PRICES['pro_promo']} тг-ге белсендіру",
                        callback_data="prof_choose_pro_promo"
                    )],
                    [InlineKeyboardButton("🎁 Или пригласить и получить +5" if lang == "ru" else "🎁 Немесе шақырып +5 алу", callback_data="menu_invite")],
                    [InlineKeyboardButton("Все тарифы" if lang == "ru" else "Барлық тарифтер", callback_data="prof_sub")],
                    [InlineKeyboardButton(t(lang, "back"), callback_data="menu_main")],
                ]
            else:
                text = t(lang, "limit_reached")
                keyboard = [
                    [InlineKeyboardButton("⭐ Оформить подписку", callback_data="prof_sub")],
                    [InlineKeyboardButton(t(lang, "back"), callback_data="menu_main")],
                ]

            await query.edit_message_text(
                text,
                reply_markup=InlineKeyboardMarkup(keyboard),
                parse_mode=ParseMode.MARKDOWN
            )
            return

        # Выбор языка всегда относится только к текущему документу. Не используем
        # язык из профиля и не оставляем его от предыдущей генерации — язык
        # попадает в context.user_data["doc_lang"] только явным выбором пользователя
        # на экране ниже (или на экране выбора языка после выбора ученика).
        context.user_data.pop("doc_lang", None)
        context.user_data["doc_type"] = doc_type
        context.user_data.pop("_question_set_key", None)
        context.user_data.pop("_question_order", None)

        # Для документов по ученику/ребёнку — СНАЧАЛА предложить выбрать из базы,
        # и только потом (внутри _use_student_data, после выбора) спросить язык.
        # Порядок важен: раньше это было мёртвым кодом ниже недостижимого return —
        # экран выбора из базы никогда не показывался, ни из меню, ни из агента.
        if doc_type in STUDENT_LINKED_DOC_TYPES:
            students = await self.db.get_students(user_id)
            if students:
                is_kg = user.get("role") == "kindergarten"
                title = ("👥 *Выберите воспитанника из базы:*" if is_kg else "👥 *Выберите ученика из базы:*") if lang == "ru" \
                    else ("👥 *Базадан баланы таңдаңыз:*" if is_kg else "👥 *Базадан оқушыны таңдаңыз:*")
                await query.edit_message_text(title, reply_markup=self._student_picker(students, lang), parse_mode=ParseMode.MARKDOWN)
                return
            # База пуста — сразу переходим к "Ввести вручную", как и предполагает
            # экран выбора из базы, когда учеников/воспитанников ещё нет.
            await self._use_student_data(query, context, user_id, user, lang, 0)
            return

        # Циклограмма и мониторинг развития НЕ спрашиваются здесь напрямую — язык
        # выбирается на общем экране ниже, а дальнейшую диспетчеризацию на их
        # специфичные сценарии делает обработчик doc_lang_* в callback() (там уже
        # корректно вызывает _start_cycle_schedule / _start_development_monitoring
        # после того как context.user_data["doc_lang"] явно установлен).
        doc_name = DOC_NAMES.get(lang, DOC_NAMES["ru"]).get(doc_type, doc_type)
        await query.edit_message_text(
            (f"📄 *{doc_name}*\n{DIVIDER}\n🌐 На каком языке создать документ?" if lang == "ru"
             else f"📄 *{doc_name}*\n{DIVIDER}\n🌐 Құжатты қандай тілде жасау керек?"),
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🇷🇺 Русский", callback_data="doc_lang_ru"), InlineKeyboardButton("🇰🇿 Қазақша", callback_data="doc_lang_kz")],
                [InlineKeyboardButton("🇬🇧 English", callback_data="doc_lang_en")],
                [InlineKeyboardButton(t(lang, "back"), callback_data="menu_create")],
            ]),
            parse_mode=ParseMode.MARKDOWN,
        )

    async def _start_cycle_schedule(self, query, context, user, lang):
        from handlers import cycle_form
        # ВАЖНО: язык документа берём строго из doc_lang, выбранного пользователем
        # для ЭТОГО документа — не из языка интерфейса и не из сохранённого старого
        # профильного языка. Эта строка уже однажды чинила похожую ошибку — не откатывать.
        lang = context.user_data.get("doc_lang", lang)
        answers = {
            "organization": user.get("school", ""),
            "educator_name": user.get("name", ""),
            "lang": context.user_data.get("doc_lang", user.get("lang", lang)),
        }
        # age_group в существующем профиле сада содержит название группы/возраст.
        if user.get("age_group"):
            answers["group"] = user["age_group"]

        # Данные, которые ИИ-агент извлёк из свободного сообщения ("сделай циклограмму
        # на тему Транспорт") — применяем только релевантные этому документу ключи,
        # поверх данных профиля (сообщение пользователя важнее общих настроек профиля).
        answers.update(_pop_concierge_prefill(context, allowed_keys={"week_topic", "period", "events", "group"}))

        questions = []
        if not answers.get("group"):
            questions.append({"key": "group", "q": "Для какой группы циклограмма и какой возраст детей? Например: средняя группа, 3–4 года" if lang == "ru" else "Циклограмма қай топқа керек және балалардың жасы нешеде? Мысалы: ортаңғы топ, 3–4 жас"})
        elif not cycle_form.age_text(answers["group"], lang):
            questions.append({"key": "age", "q": "Какой возраст детей в группе? Например: 3–4 года" if lang == "ru" else "Топтағы балалардың жасы нешеде? Мысалы: 3–4 жас"})
        questions.extend([
            {"key": "period", "q": "На какую неделю или даты нужна циклограмма?" if lang == "ru" else "Қай аптаға немесе қай күндерге керек?"},
            {"key": "week_topic", "q": "Какая тема недели? Например: Домашние животные, Лето, Транспорт" if lang == "ru" else "Аптаның тақырыбы қандай? Мысалы: Үй жануарлары, Жаз, Көлік"},
            {"key": "events", "q": "Есть обязательные занятия, праздники или мероприятия на этой неделе? Если нет, напишите: нет" if lang == "ru" else "Осы аптада міндетті сабақтар, мерекелер немесе іс-шаралар бар ма? Егер жоқ болса, «жоқ» деп жазыңыз"},
        ])
        questions = limit_first_document_questions(
            KINDERGARTEN_CYCLE_SCHEDULE,
            questions,
            bool(context.user_data.get("onboard_quick_start"))
            and (bool(context.user_data.get("demo_first")) or not (user or {}).get("free_used", 0)),
        )

        context.user_data["doc_type"] = KINDERGARTEN_CYCLE_SCHEDULE
        # ВАЖНО: здесь НЕ должно быть user.get("document_lang")/user.get("doc_language") —
        # это перезаписывало бы только что правильно выбранный пользователем язык
        # старым сохранённым значением из профиля (тот самый баг, который эта функция
        # уже один раз исправляла строкой выше). `lang` здесь уже корректно равен
        # context.user_data["doc_lang"], установленному явным выбором пользователя.
        context.user_data["doc_lang"] = lang
        context.user_data["doc_answers"] = answers
        context.user_data["questions"] = questions
        context.user_data["q_index"] = 0
        context.user_data["step"] = "waiting_answer"
        doc_name = DOC_NAMES.get(context.user_data["doc_lang"], DOC_NAMES["ru"])[KINDERGARTEN_CYCLE_SCHEDULE]
        await self._ask_question(query.message, context, lang, 0, edit=True, query=query, doc_name=doc_name)

    async def _start_development_monitoring(self, query, context, user, lang):
        doc_lang = context.user_data.get("doc_lang", lang)
        doc_type = context.user_data.get("doc_type") or DEVELOPMENT_MONITORING
        saved_group = user.get("age_group", "") if user else ""
        existing_answers = dict(context.user_data.get("doc_answers", {}))
        answers = {
            "organization": (user or {}).get("school", ""),
            "educator_name": (user or {}).get("name", ""),
            "group": saved_group,
            "age_group": saved_group,
            "director_name": (user or {}).get("director", ""),
            **existing_answers,
        }
        answers.update(_pop_concierge_prefill(context))
        context.user_data.update({
            "doc_type": doc_type,
            "doc_lang": doc_lang,
            "doc_answers": answers,
            "questions": [],
            "q_index": 0,
            "step": None,
        })
        prompt, keyboard = _monitoring_data_prompt(lang)
        await query.edit_message_text(prompt, reply_markup=keyboard)

    async def _use_student_data(self, query, context, user_id, user, lang, student_id):
        doc_type = context.user_data.get("doc_type", "")
        context.user_data["doc_answers"] = {}
        context.user_data["q_index"]     = 0

        if student_id > 0:
            student = await self.db.get_student_for_teacher(student_id, user_id)
            if student:
                grades       = json.loads(student.get("grades", "{}"))
                achievements = json.loads(student.get("achievements", "[]"))
                grades_str   = ", ".join(f"{k}-{v}" for k, v in grades.items()) if grades else "нет данных"
                achieve_str  = ", ".join(achievements) if achievements else "нет"
                context.user_data["doc_answers"]["student_name"] = f"{student['name']}, {student['class_name']}"
                context.user_data["doc_answers"]["performance"]  = grades_str
                context.user_data["doc_answers"]["activities"]   = achieve_str
                context.user_data["doc_answers"]["behavior"]     = student.get("behavior", "хорошее")
                context.user_data["doc_answers"]["parents"]      = student.get("parents", "")
                context.user_data["doc_answers"]["parent_phone"] = student.get("parent_phone", "")
                context.user_data["doc_answers"]["birth_date"]   = student.get("birth_date", "")
                context.user_data["doc_answers"]["absences"]     = student.get("absences", 0)
                context.user_data["doc_answers"]["address"]      = student.get("address", "")
                context.user_data["doc_answers"]["health_group"] = student.get("health_group", "")
                # kg_individual_development_card использует другие ключи вопросов
                # (child_name/group — см. REGISTRY_QUESTIONS), а не student_name —
                # заполняем их дополнительно, не трогая маппинг выше.
                if doc_type == "kg_individual_development_card":
                    context.user_data["doc_answers"]["child_name"] = student["name"]
                    context.user_data["doc_answers"]["group"]      = student["class_name"]

        # Данные из свободного сообщения агенту важнее выбранного из базы ученика
        # только для полей, которые пользователь явно назвал в этом сообщении —
        # применяем поверх, ограничившись вопросами этого типа документа.
        q_keys = {
            q["key"] for q in (
                REGISTRY_QUESTIONS.get("ru", {}).get(doc_type)
                or DOC_QUESTIONS.get("ru", {}).get(doc_type, [])
            )
        }
        context.user_data["doc_answers"].update(_pop_concierge_prefill(context, allowed_keys=q_keys))

        # Язык документа всегда спрашивается явно у пользователя для КАЖДОГО
        # документа — не подставляется молча из старого сохранённого профильного
        # document_lang/doc_language. Раньше здесь был шорткат, который тихо брал
        # сохранённый язык и сразу начинал вопросы БЕЗ единого подтверждения —
        # именно тот класс бага с языком, который уже чинили в циклограмме.
        doc_name = DOC_NAMES.get(lang, DOC_NAMES["ru"]).get(doc_type, doc_type)
        text = f"📄 *{doc_name}*\n{DIVIDER}\n🌐 На каком языке создать документ?" if lang == "ru" else f"📄 *{doc_name}*\n{DIVIDER}\n🌐 Құжатты қандай тілде жасау керек?"
        keyboard = [
            [InlineKeyboardButton("🇷🇺 Русский", callback_data="doc_lang_ru"),
             InlineKeyboardButton("🇰🇿 Қазақша", callback_data="doc_lang_kz")],
            [InlineKeyboardButton("🇬🇧 English",  callback_data="doc_lang_en")],
        ]
        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.MARKDOWN)

    async def _ask_question(self, message, context, lang, idx, edit=False, query=None, doc_name=""):
        lang = context.user_data.get("doc_lang", lang)
        qs = context.user_data.get("questions", [])

        # Пропускаем вопросы у которых уже есть ответ
        while idx < len(qs) and qs[idx]["key"] in context.user_data.get("doc_answers", {}):
            idx += 1

        context.user_data["q_index"] = idx

        if idx >= len(qs):
            if edit and query:
                await query.edit_message_text("⏳ Начинаю генерацию..." if lang == "ru" else "⏳ Жасалуда...")
            await self._generate(message, context, lang)
            return

        q      = qs[idx]
        doc_lang = context.user_data.get("doc_lang", lang)
        answers = context.user_data.get("doc_answers", {})
        question_set_key = (context.user_data.get("doc_type"), doc_lang, tuple(item["key"] for item in qs))
        if context.user_data.get("_question_set_key") != question_set_key:
            context.user_data["_question_set_key"] = question_set_key
            context.user_data["_question_order"] = [item["key"] for item in qs if item["key"] not in answers]
        question_order = context.user_data.get("_question_order", [])
        question_number = question_order.index(q["key"]) + 1
        total = len(question_order)
        bar = _progress_bar(question_number, total)
        count_label = (
            f"Question {question_number} of {total}"
            if doc_lang == "en" else
            f"Сұрақ {question_number} / {total}"
            if doc_lang == "kz" else
            f"Вопрос {question_number} из {total}"
        )

        text = (
            f"📄 *{doc_name}* {_doc_lang_name(doc_lang)}\n"
            f"{count_label}\n"
            f"{bar}\n"
            f"{DIVIDER}\n\n"
            f"{q['q']}"
        ) if doc_name else (
            f"{count_label}\n{bar}\n{DIVIDER}\n\n{q['q']}"
        )

        keyboard = []
        if idx > 0:
            keyboard.append([InlineKeyboardButton("← Назад" if lang == "ru" else "← Артқа", callback_data="doc_prev_question")])
        keyboard.append([InlineKeyboardButton(t(lang, "cancel"), callback_data="doc_cancel")])

        if edit and query:
            await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.MARKDOWN)
        else:
            await message.reply_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.MARKDOWN)

    async def handle_text(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        message = getattr(update, "effective_message", None) or getattr(update, "message", None)
        if not message or not getattr(message, "text", None):
            return
        user_id = update.effective_user.id
        user    = await self.db.get_user(user_id)
        lang    = user.get("lang", "ru") if user else "ru"
        text    = message.text.strip()
        step    = context.user_data.get("step", "")

        if step == "rating_feedback":
            doc_type = context.user_data.get("rating_doc_type", "")
            await context.bot.send_message(
                chat_id=6561112046,
                text=f"👎 Отзыв от {user_id} {user.get('name', '')} — документ {doc_type}:\n{text}"
            )
            context.user_data["step"] = None
            await message.reply_text("Спасибо, передали команде." if lang == "ru" else "Рақмет, командаға жіберілді.")
            return

        if step == "template_text":
            dtype = context.user_data.get("template_doc_type", "")
            await self.db.add_sample(dtype, lang, text, f"Текстовый образец {dtype}", user_id)
            context.user_data.clear()
            await message.reply_text("Образец сохранён. Бот будет ориентироваться на его структуру при генерации." if lang == "ru" else "Үлгі сақталды. Бот құжат жасағанда оның құрылымына бағдарланады.")
            return

        if len(text) < 1:
            if (step == "waiting_answer" and
                    context.user_data.get("doc_type") == KINDERGARTEN_CYCLE_SCHEDULE):
                qs = context.user_data.get("questions", [])
                idx = context.user_data.get("q_index", 0)
                if idx < len(qs) and qs[idx]["key"] in CYCLE_REQUIRED_FIELDS:
                    await message.reply_text(f"Заполните поле: {CYCLE_REQUIRED_FIELDS[qs[idx]['key']]}.")
                    return
            await message.reply_text(t(lang, "val_too_short"))
            return
        if len(text) > 500:
            await message.reply_text(t(lang, "val_too_long"))
            return

        if step == "waiting_answer":
            qs  = context.user_data.get("questions", [])
            idx = context.user_data.get("q_index", 0)
            if idx < len(qs):
                if qs[idx]["key"] == "week_topic" and text.strip().lower() in {"план", "не знаю", "младшая группа", "неделя младшей группы", "білмеймін", "жоспар"}:
                    await message.reply_text("Уточните тему недели: например, «Домашние животные» или «Транспорт»." if lang == "ru" else "Апта тақырыбын нақтылаңыз: мысалы, «Үй жануарлары» немесе «Көлік».")
                    return
                context.user_data["doc_answers"][qs[idx]["key"]] = text
            doc_type = context.user_data.get("doc_type", "")
            doc_lang = context.user_data.get("doc_lang", lang)
            doc_name = DOC_NAMES.get(doc_lang, DOC_NAMES["ru"]).get(doc_type, "")
            if doc_type == DEVELOPMENT_MONITORING and idx + 1 >= len(qs) and text.strip().lower() in {"пустой", "бос", "blank", "empty"}:
                await self._generate_monitoring(message, context, lang)
            elif doc_type == DEVELOPMENT_MONITORING and idx + 1 >= len(qs):
                prompt, keyboard = _monitoring_data_prompt(lang)
                await message.reply_text(prompt, reply_markup=keyboard)
            else:
                await self._ask_question(message, context, lang, idx + 1, doc_name=doc_name)

        elif step == "monitoring_data":
            parsed = _parse_monitoring_submission(text)
            if len(parsed["rows"]) != 5:
                retry_text = {
                    "ru": "Не получилось распознать 5 строк наблюдений. Пришлите одним сообщением ровно 5 строк — по одной на каждую область развития (пример есть в сообщении выше).",
                    "kz": "Бақылаудың 5 жолын тану мүмкін болмады. Әр салаға бір жолдан, | арқылы 4 мәнмен, дәл 5 жол жіберіңіз.",
                    "en": "I couldn't read 5 observation rows. Send exactly 5 lines, one per area, with 4 values separated by |.",
                }.get(lang, "Send exactly 5 observation rows with 4 values separated by |.")
                await message.reply_text(retry_text)
                return
            context.user_data["doc_answers"].update(parsed)
            context.user_data["step"] = None
            await self._generate_monitoring(message, context, lang)

        elif step == "help_write":
            await self._handle_help_write(update, context, user, lang, text)

    async def handle_document(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if context.user_data.get("step") != "template_word":
            return
        message = getattr(update, "effective_message", None) or getattr(update, "message", None)
        if not message or not getattr(message, "document", None):
            return
        user = await self.db.get_user(update.effective_user.id)
        lang = user.get("lang", "ru") if user else "ru"
        if not user or user.get("role") != "kindergarten":
            context.user_data.clear()
            await message.reply_text(
                "📄 Загрузка образцов доступна только воспитателям детского сада."
                if lang == "ru" else
                "📄 Үлгі жүктеу тек балабақша тәрбиешілеріне қолжетімді."
            )
            return
        document = message.document
        name = document.file_name or "template.docx"
        if not name.lower().endswith(".docx"):
            await message.reply_text("Нужен Word-файл в формате .docx. Отправьте образец ещё раз" if lang == "ru" else "Word .docx форматындағы файл қажет. Үлгіні қайта жіберіңіз")
            return
        folder = os.path.join(os.path.dirname(os.path.dirname(__file__)), "user_templates")
        os.makedirs(folder, exist_ok=True)
        dtype = context.user_data["template_doc_type"]
        path = os.path.join(folder, f"{update.effective_user.id}_{dtype}.docx")
        await (await document.get_file()).download_to_drive(custom_path=path)
        context.user_data["template_pending"] = {"doc_type": dtype, "path": path, "name": name, "metadata": {"telegram_file_id": document.file_id}}
        await message.reply_text(
            "Как использовать этот образец?" if lang == "ru" else "Бұл үлгіні қалай қолдану керек?",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Только для меня" if lang == "ru" else "Тек мен үшін", callback_data="doc_template_personal")], [InlineKeyboardButton("Для всей организации" if lang == "ru" else "Бүкіл ұйым үшін", callback_data="doc_template_org")], [InlineKeyboardButton("Отмена" if lang == "ru" else "Бас тарту", callback_data="doc_cancel")]])
        )

    async def handle_photo(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if context.user_data.get("step") != "template_photo":
            return
        message = getattr(update, "effective_message", None) or getattr(update, "message", None)
        if not message or not getattr(message, "photo", None):
            return
        user = await self.db.get_user(update.effective_user.id)
        lang = user.get("lang", "ru") if user else "ru"
        wait = await message.reply_text("🔍 Распознаю образец..." if lang == "ru" else "🔍 Үлгі танылуда...")
        try:
            file_obj = await message.photo[-1].get_file()
            import tempfile
            with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tmp:
                await file_obj.download_to_drive(tmp.name)
                path = tmp.name
            with open(path, "rb") as file:
                image_data = base64.standard_b64encode(file.read()).decode("utf-8")
            os.remove(path)
            client = anthropic.AsyncAnthropic(api_key=self.api_key)
            response = await client.messages.create(
                model="claude-haiku-4-5", max_tokens=3000,
                messages=[{"role": "user", "content": [
                    {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": image_data}},
                    {"type": "text", "text": "Распознай весь текст документа. Сохрани заголовки, разделы и таблицы в понятном текстовом виде. Не добавляй комментарии."},
                ]}],
            )
            content = response.content[0].text if response.content else ""
            await self.db.add_sample(context.user_data.get("template_doc_type", ""), lang, content, "Фото-образец", update.effective_user.id)
            context.user_data.clear()
            await wait.delete()
            await message.reply_text("Образец сохранён. Бот будет ориентироваться на его структуру при генерации." if lang == "ru" else "Үлгі сақталды. Бот құжат жасағанда оның құрылымына бағдарланады.")
        except Exception as exc:
            print(f"Template photo recognition error: {exc}")
            await wait.delete()
            await message.reply_text("Не удалось распознать фото. Попробуйте более чёткое изображение." if lang == "ru" else "Фотоны тану мүмкін болмады. Анығырақ сурет жіберіңіз.")

    async def _reward_referrer_if_needed(self, context, user_id: int):
        """Реферальный бонус: когда приглашённый создал ПЕРВЫЙ документ, пригласившему
        начисляется +5 документов (раньше обещалось в тексте, но add_bonus_docs /
        mark_ref_rewarded нигде не вызывались — бонус не начислялся никогда)."""
        try:
            invited = await self.db.get_user(user_id)
            referrer_id = (invited or {}).get("referred_by")
            if not referrer_id or (invited.get("ref_rewarded") or 0):
                return
            if int(referrer_id) == int(user_id):
                return
            await self.db.mark_ref_rewarded(user_id)
            await self.db.add_bonus_docs(int(referrer_id), 5)
            referrer = await self.db.get_user(int(referrer_id))
            lang = (referrer or {}).get("lang") or "ru"
            text = ("🎉 Ваш коллега создал первый документ — вам начислено *+5 бесплатных документов*!"
                    if lang == "ru" else
                    "🎉 Әріптесіңіз алғашқы құжатын жасады — сізге *+5 тегін құжат* қосылды!")
            await context.bot.send_message(chat_id=int(referrer_id), text=text, parse_mode=ParseMode.MARKDOWN)
        except Exception:
            import logging
            logging.getLogger(__name__).exception("referral reward failed")

    async def _show_referral_after_first_rating(self, query, user, lang):
        if user and not user.get("subscribed") and user.get("free_used") == 1:
            await query.message.reply_text(
                "Поделитесь с коллегой — получите +5 документов:" if lang == "ru" else "Әріптеспен бөлісіңіз — +5 құжат аласыз:",
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("📤 Поделиться" if lang == "ru" else "📤 Бөлісу", callback_data="menu_invite")]])
            )

    async def _generate_monitoring(self, message, context, lang):
        # ВАЖНО: во всех местах, откуда вызывается эта функция, разрешаем
        # выбранный пользователем язык документа (doc_lang), а данные детей и
        # группы автоматически подтягиваем из БД и профиля воспитателя.
        lang = context.user_data.get("doc_lang", lang)
        doc_type = context.user_data.get("doc_type") or DEVELOPMENT_MONITORING
        from handlers.word_generator import generate_word

        user = await self.db.get_user(message.chat_id) or {}
        answers = dict(context.user_data.get("doc_answers", {}))
        saved_group = user.get("age_group", "") or ""
        answers.setdefault("organization", user.get("school", ""))
        answers.setdefault("educator_name", user.get("name", ""))
        answers.setdefault("director_name", user.get("director", ""))
        if saved_group:
            answers.setdefault("group", saved_group)
            answers.setdefault("age_group", saved_group)

        raw_children = str(answers.get("children", "")).strip()
        is_blank = raw_children.lower() in {"пустой", "бос", "blank", "empty"}
        children = (
            ["—"] * 15
            if is_blank
            else [
                x.strip()
                for x in raw_children.replace("\n", ",").split(",")
                if x.strip() and x.strip().lower() not in {"автоматически", "автоматты", "automatic"}
            ]
        )
        rows = answers.get("rows", [])
        from handlers import doc_quality
        if not rows and (answers.get("child_name") or answers.get("student_name")) and doc_quality.has_observations(answers.get("observations")):
            import anthropic
            async with typing_action(context.bot, message.chat_id):
                rows = await doc_quality.observation_rows(anthropic.AsyncAnthropic(api_key=self.api_key), answers, lang, now_local().month)

        # Автоматически подтягиваем воспитанников из базы, если список не задан вручную
        children_records = []
        if not is_blank and not children and not answers.get("child_name") and not rows:
            try:
                students = await self.db.get_students(message.chat_id)
                for s in students or []:
                    children_records.append({
                        "name": s.get("name", ""),
                        "birth_date": s.get("birth_date", ""),
                        "group": s.get("class_name") or answers.get("group") or saved_group,
                    })
            except Exception:
                pass

        doc_title = DOC_NAMES.get(lang, DOC_NAMES["ru"]).get(doc_type, DOC_NAMES["ru"][DEVELOPMENT_MONITORING])
        filename = generate_word(
            "",
            doc_title,
            teacher_name=answers.get("educator_name", ""),
            director_name=answers.get("director_name", ""),
            monitoring_data={
                **answers,
                "children": children,
                "children_records": children_records,
                "rows": rows,
                "lang": lang,
            },
            registry_doc_type=doc_type,
            lang=lang,
        )
        caption_text = {
            "ru": f"📄 {doc_title}",
            "kz": f"📄 {doc_title}",
            "en": f"📄 {doc_title}",
        }.get(lang, f"📄 {doc_title}")
        out_name = "Жеке_даму_картасы" if lang == "kz" else ("Карта_развития" if lang == "ru" else "Development_Card")
        with open(filename, "rb") as f:
            await message.reply_document(
                document=f,
                filename=f"{out_name}_{now_local().strftime('%d%m%Y')}.docx",
                caption=caption_text,
            )
        os.remove(filename)
        document_id = await self.db.save_document(message.chat_id, doc_type, doc_title, "", 100)
        await self._reward_referrer_if_needed(context, message.chat_id)
        await self.db.upsert_user(message.chat_id, {
            "last_doc_type": doc_type,
            "last_doc_date": now_local().isoformat(),
        })
        await self.db.log_analytics(message.chat_id, doc_type, 100, lang)
        if user and not user.get("subscribed"):
            await self.db.increment_free(message.chat_id)
            user = await self.db.get_user(message.chat_id) or user
        context.user_data.clear()
        await self._send_post_document_actions(message, context, lang, user, doc_type, document_id)

    async def _send_post_document_actions(self, message, context, lang, user, doc_type, document_id):
        """Единый следующий шаг после любого Word-файла."""
        # Контекст нужен обработчику кнопки «Оценить документ».
        context.user_data["rating_doc_type"] = doc_type
        context.user_data["rating_doc_id"] = document_id
        ref_code = user.get("ref_code")
        if not ref_code:
            ref_code = await self.db.generate_unique_ref_code()
            await self.db.upsert_user(message.chat_id, {"ref_code": ref_code})
        username = context.bot.username or (await context.bot.get_me()).username
        ref_link = f"https://t.me/{username}?start=ref_{ref_code}"
        share_text = quote(
            "Создал документ за 30 секунд в @docurakz_bot 🚀\n"
            f"Попробуй бесплатно: {ref_link}\n"
            "Ты получишь +2 документа, я +5"
        )
        share_url = f"https://t.me/share/url?url={quote(ref_link)}&text={share_text}"
        fresh_user = await self.db.get_user(message.chat_id) or user
        ru = lang != "kz"
        if profile_missing(fresh_user) and context.user_data.get("last_doc"):
            # Документ без ФИО и организации: одно понятное предложение вместо меню из шести кнопок.
            await message.reply_text(
                ("📄 Документ готов!\n\nСтроки «Педагог», «Руководитель» и «Организация» в нём пустые — я пока не знаю ваших данных. "
                 "Ответьте на 3 коротких вопроса, и я пришлю этот же документ уже заполненным. В следующих документах данные будут подставляться сами.")
                if ru else
                ("📄 Құжат дайын!\n\n«Педагог», «Басшы» және «Ұйым» жолдары бос — мен әлі сіздің деректеріңізді білмеймін. "
                 "3 қысқа сұраққа жауап беріңіз, мен дәл осы құжатты толтырылған түрде жіберемін. Келесі құжаттарда деректер өздігінен қойылады."),
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("✍️ Заполнить и получить документ" if ru else "✍️ Толтырып, құжатты алу", callback_data="onboard_save_profile")],
                    [InlineKeyboardButton("Не нужно" if ru else "Қажет емес", callback_data="onboard_skip_profile")],
                ]),
            )
            return
        keyboard = [
            [InlineKeyboardButton("📄 Создать ещё" if ru else "📄 Тағы жасау", callback_data="menu_create")],
            [InlineKeyboardButton("⭐ Оценить" if ru else "⭐ Бағалау", callback_data="doc_rate"),
             InlineKeyboardButton("📤 Коллеге" if ru else "📤 Әріптеске", url=share_url)],
            [InlineKeyboardButton("🏠 Главное меню" if ru else "🏠 Басты мәзір", callback_data="menu_main")],
        ]
        text = "📄 Документ готов! Что дальше?" if ru else "📄 Құжат дайын! Келесі не?"
        from handlers.tips import next_tip
        tip = next_tip(fresh_user, "ru" if ru else "kz", fresh_user.get("free_used", 0) or 0)
        if tip:
            text += "\n\n" + tip[0]
            if tip[1]:
                keyboard.insert(1, [InlineKeyboardButton(tip[1], callback_data=tip[2])])
        await message.reply_text(
            text,
            reply_markup=InlineKeyboardMarkup(keyboard),
        )

    async def resend_last_with_profile(self, message, context, lang) -> bool:
        """Тот же документ, но с ФИО/организацией из профиля. Без обращения к ИИ."""
        last = context.user_data.get("last_doc")
        if not last:
            return False
        user = await self.db.get_user(message.chat_id) or {}
        from handlers.word_generator import generate_word
        data = dict(last.get("word_data") or {})
        data["organization"] = user.get("school") or data.get("organization") or ""
        data["educator_name"] = user.get("name") or data.get("educator_name") or ""
        doc_type = last["doc_type"]
        try:
            filename = generate_word(
                last["result"], last["doc_name"], user.get("name") or "",
                director_name=user.get("director") or "",
                cycle_data=data if doc_type == KINDERGARTEN_CYCLE_SCHEDULE else None,
                monitoring_data=data if doc_type == "kg_individual_development_card" else None,
                perspective_data=data if data.get("plan") else None,
                registry_doc_type=doc_type, lang=last.get("doc_lang", lang),
            )
            with open(filename, "rb") as f:
                await message.reply_document(
                    document=f, filename=f"{last['doc_name']}_{now_local().strftime('%d%m%Y')}.docx",
                    caption="📄 Тот же документ — уже с вашими данными" if lang != "kz" else "📄 Сол құжат — енді сіздің деректеріңізбен",
                )
            os.remove(filename)
            return True
        except Exception as exc:
            print(f"Resend with profile failed: {exc}")
            return False

    async def _handle_help_write(self, update, context, user, lang, user_input):
        field    = context.user_data.get("help_field", "")
        doc_type = context.user_data.get("doc_type", "")
        doc_lang = context.user_data.get("doc_lang", lang)
        doc_name = DOC_NAMES.get(doc_lang, DOC_NAMES["ru"]).get(doc_type, "")
        is_kg    = user.get("role") == "kindergarten"

        if is_kg:
            context_line = f"Возрастная группа: {user.get('age_group') or 'не указана'}."
            asker = "Воспитатель"
        else:
            context_line = f"Предмет: {user.get('subject') or 'не указан'}, классы: {user.get('classes') or 'не указаны'}."
            asker = "Учитель"

        client = anthropic.AsyncAnthropic(api_key=self.api_key)
        lang_target = "казахском" if doc_lang == "kz" else ("английском" if doc_lang == "en" else "русском")
        prompt = (
            f"{asker} просит помочь составить текст для поля «{field}» документа «{doc_name}».\n"
            f"{context_line}\n"
            f"Что хочет сказать: {user_input}\n\n"
            f"Предложи 2 коротких варианта официального текста для вставки в документ на {lang_target} языке."
        )
        msg = await client.messages.create(
            model="claude-haiku-4-5",
            max_tokens=400,
            messages=[{"role": "user", "content": prompt}]
        )
        result = msg.content[0].text if msg.content else ""
        context.user_data["step"] = "waiting_answer"
        help_title = "✍️ *Варианты текста:*" if lang == "ru" else "✍️ *Мәтін нұсқалары:*"
        help_sub = "_Скопируйте нужный вариант и отправьте_" if lang == "ru" else "_Қажетті нұсқаны көшіріп алып жіберіңіз_"
        message = getattr(update, "effective_message", None) or getattr(update, "message", None)
        if message:
            await message.reply_text(
                f"{help_title}\n\n{result}\n\n{DIVIDER}\n{help_sub}",
                parse_mode=ParseMode.MARKDOWN
            )

    async def _generate_failed_text(self, lang):
        return (
            "⚠️ Не получилось создать документ — сервис ИИ сейчас не ответил.\n"
            "Ваши ответы сохранены, бесплатная попытка не списана. Нажмите «Повторить» через минуту."
        ) if lang != "kz" else (
            "⚠️ Құжат жасалмады — ИИ сервисі қазір жауап бермеді.\n"
            "Жауаптарыңыз сақталды, тегін әрекет есептелмеді. Бір минуттан кейін «Қайталау» басыңыз."
        )

    async def _generation_failed(self, message, user_id, doc_type, lang, exc):
        print(f"Generation failed for {user_id} ({doc_type}): {type(exc).__name__}: {exc}")
        try:
            await self.db.log_funnel_event(user_id, "generation_failed", doc_type)
        except Exception:
            pass
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("🔄 Повторить" if lang != "kz" else "🔄 Қайталау", callback_data="gen_retry")],
            [InlineKeyboardButton("🏠 " + ("Главное меню" if lang != "kz" else "Басты мәзір"), callback_data="menu_main")],
        ])
        await message.reply_text(await self._generate_failed_text(lang), reply_markup=kb)

    async def _generate(self, message, context, lang):
        # Метка «идёт генерация» сохраняется вместе с диалогом. Если бот перезапустится
        # посреди генерации (деплой), при старте он напишет учителю и предложит повторить —
        # раньше учитель навсегда оставался с сообщением «Генерирую…».
        context.user_data["generating"] = {
            "chat_id": message.chat_id, "lang": lang,
            "doc_type": context.user_data.get("doc_type", ""),
            "doc_lang": context.user_data.get("doc_lang", lang),
            "doc_answers": dict(context.user_data.get("doc_answers", {}) or {}),
        }
        try:
            await context.application.update_persistence()
        except Exception:
            pass
        try:
            return await self._generate_impl(message, context, lang)
        finally:
            context.user_data.pop("generating", None)

    async def _generate_impl(self, message, context, lang):
        user_id  = message.chat_id
        user     = await self.db.get_user(user_id)
        doc_type = context.user_data.get("doc_type", "")
        doc_lang = context.user_data.get("doc_lang", lang)
        # Служебные сообщения («Генерирую…», «Документ готов») — на языке интерфейса,
        # а не документа: раньше при казахском документе и русском интерфейсе
        # бот переходил на казахский посреди сценария.
        if user and user.get("lang") in ("ru", "kz"):
            lang = user["lang"]
        answers  = context.user_data.get("doc_answers", {})
        doc_name = DOC_NAMES.get(doc_lang, DOC_NAMES["ru"]).get(doc_type, doc_type)
        ui_doc_name = DOC_NAMES.get(lang, DOC_NAMES["ru"]).get(doc_type, doc_name)

        if doc_type == KINDERGARTEN_CYCLE_SCHEDULE:
            missing = validate_cycle_schedule_answers(answers)
            if missing:
                await message.reply_text("Не могу создать циклограмму. Заполните поле: " + ", ".join(missing) + ".")
                return

        if doc_type in {DEVELOPMENT_MONITORING, "kg_individual_development_card", "kg_monitoring"}:
            await self._generate_monitoring(message, context, lang)
            return

            return

        # Красивое сообщение о генерации
        gen_msgs = {
            "ru": f"⚙️ *Готовлю документ «{ui_doc_name}»...*\n\n🌐 Язык: {_doc_lang_name(doc_lang)}\n⏱ Обычно это занимает 1–2 минуты\n\n_Чтобы отменить, напишите /cancel_",
            "kz": f"⚙️ *«{ui_doc_name}» құжаты дайындалуда...*\n\n🌐 Тіл: {_doc_lang_name(doc_lang)}\n⏱ Әдетте 1–2 минут алады\n\n_Болдырмау үшін /cancel жазыңыз_",
            "en": f"⚙️ *Generating {ui_doc_name}...*\n\n🌐 Language: {_doc_lang_name(doc_lang)}\n⭐ Quality: auto-check\n\n_Type /cancel to stop_",
        }
        gen_text = gen_msgs.get(lang, gen_msgs["ru"])
        # Предупреждение о пустом профиле здесь не показываем: новичка оно пугает
        # и выглядит как ошибка. После документа бот сам предлагает заполнить поля.
        await message.reply_text(gen_text, parse_mode=ParseMode.MARKDOWN)

        from handlers import doc_quality
        answers_text  = "\n".join(f"- {k}: {doc_quality.explain_auto(v)}" for k, v in answers.items()
                                  if v not in (None, "", "None") and k != "source_text")
        if answers.get("source_text"):
            answers_text += f"\nСООБЩЕНИЕ ПОЛЬЗОВАТЕЛЯ (учти все детали из него):\n{answers['source_text']}"

        # Профиль пользователя — подставляем автоматически
        profile_ctx = _build_profile_context(user, doc_lang)

        # Расписание из агентной памяти (если загружено) — только если реально есть данные
        schedule_ctx = ""
        try:
            from handlers.agent import AgentHandler
            schedule_ctx = await AgentHandler(self.db, self.api_key).get_context_for_generation(user_id)
        except Exception:
            pass

        system_prompt = get_system_prompt(user, doc_lang)

        # Образцы, загруженные админом для этого типа документа — добавляем как эталон
        samples_ctx = ""
        try:
            samples = await self.db.get_samples_for_type(doc_type, doc_lang, limit=1)
            if not samples:
                # Образец может быть на другом языке: используем его только как
                # каркас, а текст результата всё равно создаём на doc_lang.
                samples = [s for s in await self.db.get_all_samples(limit=200) if s["doc_type"] == doc_type and s["is_active"]][:1]
            if samples:
                samples_ctx = "\nЭТАЛОННЫЙ ОБРАЗЕЦ (используй только структуру, порядок разделов и формат таблиц; текст переведи на выбранный язык):\n" + samples[0]["content"][:3000]
        except Exception:
            pass

        # Личный Word-образец воспитателя — прочитать и передать генератору,
        # иначе сохранённый файл никак не влияет на результат.
        try:
            personal_template = await self.db.get_user_template(user_id, doc_type)
            if personal_template and os.path.exists(personal_template["file_path"]):
                from docx import Document
                template_doc = Document(personal_template["file_path"])
                template_parts = [p.text.strip() for p in template_doc.paragraphs if p.text.strip()]
                for table in template_doc.tables:
                    for row in table.rows:
                        cells = [cell.text.strip() for cell in row.cells]
                        if any(cells):
                            template_parts.append(" | ".join(cells))
                template_text = "\n".join(template_parts)[:5000]
                if template_text:
                    samples_ctx += (
                        "\nЛИЧНЫЙ ОБРАЗЕЦ ПОЛЬЗОВАТЕЛЯ (сохрани его структуру, "
                        "названия блоков и формат таблиц):\n" + template_text
                    )
        except Exception as exc:
            print(f"Template read error: {exc}")

        language_instruction = {
            "ru": "Пиши весь документ только на русском языке.",
            "kz": "Құжаттың барлық мәтінін тек қазақ тілінде жаз. Орысша үлгі берілсе де, оны аударып, тек құрылымы мен кесте қаңқасын сақта.",
            "en": "Write the entire document only in English. If the sample is in another language, translate its text while preserving only its structure and table layout.",
        }.get(doc_lang, "Пиши весь документ только на русском языке.")
        user_prompt = (
            f"{language_instruction}\n"
            f"Создай документ: {doc_name}\n\n"
            f"{profile_ctx}\n"
            f"{schedule_ctx}\n"
            f"{samples_ctx}\n\n"
            f"Данные для этого документа:\n{answers_text}\n\n"
            f"Используй только данные из профиля и ответов. Неизвестные поля оставляй пустыми, не выдумывай и не подставляй «[уточнить]»."
        )

        # Схема документа на языке документа: заголовки, шапки таблиц, дни недели.
        # Ставится в конец промпта — перебивает русские названия из правил и образцов.
        user_prompt += "\n" + build_structure_instruction(doc_type, doc_lang)
        base_prompt = user_prompt

        if doc_type == KINDERGARTEN_CYCLE_SCHEDULE:
            user_prompt += (
                "\n\nЭто циклограмма для детского сада. Не выдумывай даты, ФИО,"
                " организацию, режим дня или мероприятия. Составь только нейтральные"
                " планируемые идеи по указанной теме; мероприятия используй только если"
                " пользователь указал их явно."
            )

        client  = anthropic.AsyncAnthropic(api_key=self.api_key)
        result  = ""
        score   = 0
        attempts = 0
        cycle_grid = None
        perspective = None
        if doc_type == "kg_perspective_plan":
            # Перспективный план — таблица по форме приказа №130: виды ОД по возрасту + задачи на месяц.
            from handlers import perspective_form
            try:
                p_prompt, p_ods = perspective_form.build_prompt(answers, doc_lang)
                async with typing_action(context.bot, user_id):
                    p_msg = await client.messages.create(model=GEN_MODEL, max_tokens=6000, messages=[{"role": "user", "content": p_prompt}])
                perspective = perspective_form.parse_ai(p_msg.content[0].text if p_msg.content else "", p_ods)
            except Exception as exc:
                print(f"Perspective plan failed: {exc}")
            if perspective:
                result = perspective_form.plan_text(perspective, p_ods)
                score = 90
                attempts = 2
        if doc_type == KINDERGARTEN_CYCLE_SCHEDULE:
            # Циклограмма собирается таблицей: просим у ИИ конкретный план по дням и блокам,
            # а не общий текст (раньше текст ИИ не попадал в файл — ячейки были шаблонными).
            try:
                async with typing_action(context.bot, user_id):
                    cycle_grid = await cycle_grid_from_ai(client, answers, user, doc_lang)
            except Exception as exc:
                print(f"Cycle grid failed: {exc}")
                if not cycle_grid:
                    await self._generation_failed(message, user_id, doc_type, lang, exc)
                    return
            if cycle_grid:
                result = cycle_grid_text(cycle_grid, doc_lang)
                score = 90
                attempts = 2  # отдельная проверка качества не нужна

        # Документы о фактах не «дополняем»: пустая строка лучше выдумки в акте или характеристике
        max_attempts = 1 if doc_type in doc_quality.FACT_DOCS else 2
        while score < IMPROVE_BELOW and attempts < max_attempts:
            attempts += 1
            if attempts > 1:
                improve_msg = {
                    "ru": "🔄 *Улучшаю качество...*\n_Почти готово!_",
                    "kz": "🔄 *Сапаны жақсартуда...*\n_Аз қалды!_",
                    "en": "🔄 *Improving...*\n_Almost done!_",
                }
                await message.reply_text(improve_msg.get(lang, improve_msg["ru"]), parse_mode=ParseMode.MARKDOWN)

            try:
                async with typing_action(context.bot, user_id):
                    msg = await client.messages.create(
                        model=GEN_MODEL,
                        max_tokens=GEN_MAX_TOKENS,
                        system=system_prompt,
                        messages=[{"role": "user", "content": user_prompt}]
                    )
            except Exception as exc:
                if result:
                    # Улучшение не удалось — отдаём первый вариант, он уже есть.
                    print(f"Improve pass failed: {exc}")
                    break
                await self._generation_failed(message, user_id, doc_type, lang, exc)
                return
            result = msg.content[0].text if msg.content else ""
            # Страховка: если модель всё же оставила русские подписи структуры
            # (шапка таблицы, заголовки, «Предмет:») в казахском/английском документе —
            # заменяем их детерминированно. Содержимое документа не затрагивается.
            result = fix_title(localize_labels(result, doc_lang), doc_type, doc_lang)

            if getattr(msg, "stop_reason", "") == "max_tokens":
                print(f"Generation hit max_tokens for {doc_type}")
            try:
                eval_msg = await client.messages.create(
                    model=EVAL_MODEL,
                    max_tokens=10,
                    messages=[{"role": "user", "content": SELF_EVAL_PROMPT.format(document=result[:3000])}]
                )
                eval_text = eval_msg.content[0].text if eval_msg.content else ""
                score = int("".join(filter(str.isdigit, eval_text.strip()[:5])))
            except Exception:
                score = 88

            if score < IMPROVE_BELOW and attempts < max_attempts:
                # Второй проход сохраняет исходное задание (язык, структура, данные):
                # раньше промпт заменялся на «Заполни все пустые поля», модель теряла
                # язык документа и начинала выдумывать ФИО, даты и организации.
                user_prompt = (
                    f"{base_prompt}\n\n"
                    f"Ниже предыдущая версия этого документа (оценка {score}/100). "
                    f"Улучши её: сделай содержание конкретнее и полнее по теме, сохрани язык и структуру. "
                    f"Не выдумывай ФИО, даты, названия организаций и цифры, которых нет в данных выше — "
                    f"такие поля оставь пустыми.\n\n{result}"
                )

        # Вычитка: отдельная проверка языка и выдуманных фактов. Правим точечно,
        # не переписывая документ заново.
        result = doc_quality.fix_words(result, doc_lang)
        async with typing_action(context.bot, user_id):
            fixes = await doc_quality.find_fixes(client, result, f"{profile_ctx}\n{answers_text}", doc_lang, (user or {}).get("role") or "")
        print(f"PROOF {doc_type} {doc_lang} fixes={len(fixes)}")
        result = doc_quality.apply_fixes(result, fixes)
        safe = [(w, g) for w, g in fixes if g]
        if cycle_grid:
            cycle_grid["days"] = {k: [doc_quality.apply_fixes(c, safe) for c in v] for k, v in cycle_grid["days"].items()}
            cycle_grid["gym"] = doc_quality.apply_fixes(cycle_grid.get("gym") or "", safe)
        if perspective:
            perspective["tasks"] = {k: doc_quality.apply_fixes(doc_quality.fix_words(v, doc_lang), safe) for k, v in perspective["tasks"].items()}

        result = ensure_ai_disclaimer(result, doc_lang)

        # Формируем Word документ
        wait_msg = await message.reply_text(
            "📄 Формирую документ..." if lang == "ru" else "📄 Құжат жасалуда..."
        )

        try:
            from handlers.word_generator import generate_word
            # word_generator читает язык таблицы из словаря cycle_data/monitoring_data
            # по ключу "lang" — раньше он проставлялся только для циклограммы; для
            # kg_individual_development_card ключа не было вообще, и таблица всегда
            # получала русские подписи независимо от выбранного языка документа.
            word_data = {**answers, "lang": doc_lang}
            word_data.setdefault("organization", user.get("school") or "")
            word_data.setdefault("educator_name", user.get("name") or "")
            if cycle_grid:
                word_data["grid"] = cycle_grid
            if perspective:
                word_data["plan"] = perspective
            filename = generate_word(
                result,
                doc_name,
                user.get("name") or "",
                director_name=user.get("director") or "",
                cycle_data=word_data if doc_type == KINDERGARTEN_CYCLE_SCHEDULE else None,
                monitoring_data=word_data if doc_type == "kg_individual_development_card" else None,
                perspective_data=word_data if perspective else None,
                registry_doc_type=doc_type,
                lang=doc_lang,
            )
            with open(filename, "rb") as f:
                caption = {
                    "ru": f"📄 *{doc_name}*\n✅ Готов к печати",
                    "kz": f"📄 *{doc_name}*\n✅ Басуға дайын",
                    "en": f"📄 *{doc_name}*\n✅ Ready to print",
                }
                sent_doc = await message.reply_document(
                    document=f,
                    filename=f"{doc_name}_{now_local().strftime('%d%m%Y')}.docx",
                    caption=caption.get(lang, caption.get(doc_lang, caption["ru"])),
                    parse_mode=ParseMode.MARKDOWN
                )
                sent_file_id = getattr(getattr(sent_doc, "document", None), "file_id", None)
            os.remove(filename)
        except Exception as e:
            print(f"Word error: {e}")
            import traceback
            traceback.print_exc()
            for chunk in range(0, len(result), 4000):
                await message.reply_text(result[chunk:chunk+4000])

        try:
            await wait_msg.delete()
        except Exception:
            pass

        # Сохранить в БД
        document_id = await self.db.save_document(user_id, doc_type, doc_name, result, score)
        if locals().get("sent_file_id"):
            await self.db.set_document_file(document_id, sent_file_id)
        await self._reward_referrer_if_needed(context, user_id)
        await self.db.upsert_user(user_id, {
            "last_doc_type": doc_type,
            "last_doc_date": now_local().isoformat(),
        })
        await self.db.log_analytics(user_id, doc_type, score, doc_lang)

        # Обновляем счётчик бесплатных.
        fresh_user = await self.db.get_user(user_id)
        if not fresh_user.get("subscribed"):
            await self.db.increment_free(user_id)
            fresh_user = await self.db.get_user(user_id)

        # Показываем кнопки после документа. Сохраняем, из чего собран файл, —
        # чтобы после заполнения профиля прислать тот же документ с ФИО (без ИИ).
        last_doc = {"doc_type": doc_type, "doc_name": doc_name, "result": result, "doc_lang": doc_lang,
                    "word_data": word_data if 'word_data' in locals() else {**answers, "lang": doc_lang}}
        context.user_data.clear()
        context.user_data["last_doc"] = last_doc
        await self._send_post_document_actions(message, context, lang, fresh_user or user, doc_type, document_id)
