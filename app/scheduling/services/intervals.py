"""Интервалы участника черновика: разбор HH:MM, добавление и удаление.

Ввод формы — `<input type="time">` с точностью до минуты: любое HH:MM
без округления к 5 минутам. На сервере строка парсится в минуты от
полуночи; в БД хранится число, а показ снова форматируется в HH:MM.

Интервал принадлежит участнику черновика. Пересечения интервалов у
одного участника разрешены, точный дубль (тот же день, те же начало и
конец у этого участника) — ошибка формы на уровне сервиса, без
ограничения в БД. У разных участников одинаковые интервалы разрешены.
"""

from collections.abc import Mapping

from sqlalchemy.orm import Session

from app.common.services.forms import text_value
from app.common.services.weekdays import weekday_is_valid
from app.scheduling.models.schedule_draft_interval import (
    MAX_MINUTE_OF_DAY,
    MIN_MINUTE_OF_DAY,
    ScheduleDraftInterval,
)
from app.scheduling.services.drafts import interval_exists

DUPLICATE_INTERVAL_ERROR = "Такой интервал уже есть у этого ученика."


def parse_time(raw: str) -> tuple[int | None, bool]:
    """«HH:MM» → минуты от полуночи; (значение, ошибка разбора).

    Пустая строка — «не указано» без ошибки. Принимается и «H:MM»: браузер
    шлёт «HH:MM», но ручная правка формы не должна ломать разбор.
    """
    if raw == "":
        return None, False
    parts = raw.split(":")
    if len(parts) != 2:
        return None, True
    hours_raw, minutes_raw = parts
    if not hours_raw.isdigit() or not minutes_raw.isdigit():
        return None, True
    hours, minutes = int(hours_raw), int(minutes_raw)
    if not 0 <= minutes <= 59:
        return None, True
    total = hours * 60 + minutes
    if not MIN_MINUTE_OF_DAY <= total <= MAX_MINUTE_OF_DAY:
        return None, True
    return total, False


def parse_interval_form(form: Mapping) -> tuple[dict, list[str]]:
    """Разбирает и проверяет форму добавления интервала.

    Возвращает `(данные, ошибки)`; данные — день недели и минуты начала и
    конца. Интервал через полночь отклоняется: `end_min > start_min`
    обязательно, отрезок принадлежит одному дню.
    """
    errors: list[str] = []

    weekday_raw = text_value(form, "weekday")
    weekday: int | None = None
    if weekday_raw == "":
        errors.append("Выберите день недели.")
    elif not weekday_raw.isdigit() or not weekday_is_valid(int(weekday_raw)):
        errors.append("Выберите день недели.")
    else:
        weekday = int(weekday_raw)

    start_min, start_error = parse_time(text_value(form, "start"))
    end_min, end_error = parse_time(text_value(form, "end"))

    if start_error:
        errors.append("Укажите корректное время начала.")
    elif start_min is None:
        errors.append("Укажите время начала.")

    if end_error:
        errors.append("Укажите корректное время окончания.")
    elif end_min is None:
        errors.append("Укажите время окончания.")

    if (
        start_min is not None
        and end_min is not None
        and end_min <= start_min
    ):
        # Включает и «через полночь»: конец должен быть позже начала.
        errors.append("Время окончания должно быть позже времени начала.")

    return {
        "weekday": weekday,
        "start_min": start_min,
        "end_min": end_min,
    }, errors


def add_interval(
    db: Session, member_id: str, data: dict
) -> tuple[ScheduleDraftInterval | None, list[str]]:
    """Добавляет интервал участнику; точный дубль у него — ошибка формы."""
    if interval_exists(
        db, member_id, data["weekday"], data["start_min"], data["end_min"]
    ):
        return None, [DUPLICATE_INTERVAL_ERROR]

    interval = ScheduleDraftInterval(
        member_id=member_id,
        weekday=data["weekday"],
        start_min=data["start_min"],
        end_min=data["end_min"],
    )
    db.add(interval)
    db.commit()
    return interval, []


def delete_interval(db: Session, interval: ScheduleDraftInterval) -> None:
    """Удаляет интервал: изменить его нельзя — только удалить и добавить."""
    db.delete(interval)
    db.commit()
