"""Контекст шаблонов модуля scheduling: список, карточка, панели, модалки.

Один модуль контекста вместо разбросанных словарей во вьюхах: шаблон
получает готовые строки состава и интервалов, а не собирает их сам
(правило AGENTS.md: шаблон бизнес-данные не форматирует).
"""

from sqlalchemy.orm import Session

from app.lesson.models.lesson import LESSON_DURATIONS
from app.scheduling.models.schedule_draft import ScheduleDraft
from app.scheduling.services.drafts import list_intervals, list_members
from app.scheduling.services.members import addable_options_json, member_row

# Заголовки модалок (одинаковы для создания и редактирования).
NEW_DRAFT_TITLE = "Новый черновик"
NEW_DRAFT_SUBTITLE = (
    "Задайте параметры будущего расписания: состав группы, длительность "
    "и число занятий в неделю."
)
EDIT_DRAFT_TITLE = "Параметры черновика"


def empty_interval_form() -> dict:
    """Пустая строка интервала: день недели и время не выбраны."""
    return {"weekday": "", "start": "", "end": ""}


def draft_form_context(
    db: Session,
    tutor_id: str,
    *,
    form: dict,
    action: str,
    title: str,
    subtitle: str,
    errors: list[str] | None = None,
    draft: ScheduleDraft | None = None,
    cancel_url: str = "/tutor/schedules",
) -> dict:
    """Контекст модалки создания/редактирования черновика.

    `cancel_url` — страница, с которой модалку открыли: ссылка
    «Закрыть без сохранения» работает и без JS, когда Alpine-кнопки
    отмены недоступны.
    """
    return {
        "form": form,
        "errors": errors or [],
        "action": action,
        "title": title,
        "subtitle": subtitle,
        "draft": draft,
        "durations": LESSON_DURATIONS,
        "cancel_url": cancel_url,
    }


def members_panel_context(
    db: Session,
    tutor_id: str,
    draft: ScheduleDraft,
    *,
    error: str | None = None,
) -> dict:
    """Контекст панели учеников: строки состава и варианты пикера."""
    rows = [
        member_row(row["member"], row["student"])
        for row in list_members(db, draft.id)
    ]
    return {
        "draft": draft,
        "members": rows,
        "options_json": addable_options_json(db, tutor_id, draft.id),
        "member_error": error,
    }


def intervals_panel_context(
    draft: ScheduleDraft,
    *,
    intervals=None,
    form: dict | None = None,
    errors: list[str] | None = None,
) -> dict:
    """Контекст панели интервалов: строки и значения строки добавления.

    Ошибок может быть несколько (день и оба времени не заполнены) —
    показываются все, как в модалке черновика.
    """
    return {
        "draft": draft,
        "intervals": intervals if intervals is not None else [],
        "interval_form": form or empty_interval_form(),
        "interval_errors": errors or [],
    }


def draft_page_context(
    db: Session, tutor_id: str, draft: ScheduleDraft
) -> dict:
    """Контекст страницы черновика: оба списка и пикер учеников."""
    members = members_panel_context(db, tutor_id, draft)
    intervals = intervals_panel_context(
        draft, intervals=list_intervals(db, draft.id)
    )
    return {**members, **intervals}


def draft_header_context(draft: ScheduleDraft) -> dict:
    """Контекст шапки карточки черновика: название и строка параметров.

    Шапка — партиал: после сохранения полей событие `schedule-saved`
    перезапрашивает её вместе с панелями, иначе название и параметры
    оставались бы прежними до перезагрузки страницы.
    """
    return {"draft": draft}
