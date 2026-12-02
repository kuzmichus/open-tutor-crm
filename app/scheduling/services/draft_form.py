"""Разбор формы черновика расписания: создание и редактирование.

Сервис не знает про FastAPI: на вход — отображение с полями формы
(`FormData` или dict), на выход — очищенные значения и список ошибок
(паттерн `group_form.py`). Правила проверяются модульными тестами без
поднятия HTTP-клиента.

Все поля формы черновика редактируемые (название, мин./макс. состав,
длительность, занятий в неделю): в отличие от группы, здесь нет
разделения на вкладки и отдельный состав формы.
"""

from collections.abc import Mapping

from app.common.services.forms import int_or_none, text_value
from app.lesson.models.lesson import LESSON_DURATIONS
from app.scheduling.models.schedule_draft import (
    MAX_LESSONS_PER_WEEK,
    MAX_MEMBERS_LIMIT,
    MIN_LESSONS_PER_WEEK,
    MIN_MEMBERS,
    NAME_MAX_LENGTH,
)


def empty_draft_form(default_duration: int) -> dict:
    """Пустая форма создания: длительность — снимок настроек профиля."""
    return {
        "name": "",
        "min_members": "2",
        "max_members": "4",
        "duration_min": str(default_duration),
        "lessons_per_week": "2",
    }


def draft_to_form(draft) -> dict:
    """Поля существующего черновика значениями формы (числа — строками)."""
    return {
        "name": draft.name,
        "min_members": str(draft.min_members),
        "max_members": str(draft.max_members),
        "duration_min": str(draft.duration_min),
        "lessons_per_week": str(draft.lessons_per_week),
    }


def form_from_data(data: dict) -> dict:
    """Значения формы из очищенных данных (повторная отрисовка с ошибкой)."""
    return {
        "name": data.get("name", ""),
        "min_members": "" if data.get("min_members") is None else str(data["min_members"]),
        "max_members": "" if data.get("max_members") is None else str(data["max_members"]),
        "duration_min": ""
        if data.get("duration_min") is None
        else str(data["duration_min"]),
        "lessons_per_week": ""
        if data.get("lessons_per_week") is None
        else str(data["lessons_per_week"]),
    }


def validate_draft_data(data: dict, skip: frozenset[str] = frozenset()) -> list[str]:
    """Проверки очищенных значений — те же правила, что в CHECK БД.

    Дублируются в writer'е: форма могла прийти в обход разбора, а БД
    ограничения проверяет только на уровне SQL. `skip` — ключи, уже
    получившие ошибку разбора («мусор вместо числа»): их правила не
    проверяются, чтобы одно поле не получило два сообщения.
    """
    errors: list[str] = []

    name = data.get("name") or ""
    if not name:
        errors.append("Укажите название черновика.")
    elif len(name) > NAME_MAX_LENGTH:
        errors.append(
            f"Название черновика не длиннее {NAME_MAX_LENGTH} символов."
        )

    min_members = data.get("min_members")
    if "min_members" not in skip:
        if min_members is None:
            errors.append("Укажите минимальный состав группы.")
        elif not MIN_MEMBERS <= min_members <= MAX_MEMBERS_LIMIT:
            errors.append(
                f"Минимальный состав — от {MIN_MEMBERS} до {MAX_MEMBERS_LIMIT}."
            )

    max_members = data.get("max_members")
    if "max_members" not in skip:
        if max_members is None:
            errors.append("Укажите максимальный состав группы.")
        elif not MIN_MEMBERS <= max_members <= MAX_MEMBERS_LIMIT:
            errors.append(
                f"Максимальный состав — от {MIN_MEMBERS} до {MAX_MEMBERS_LIMIT}."
            )

    if (
        "min_members" not in skip
        and "max_members" not in skip
        and min_members is not None
        and max_members is not None
        and min_members > max_members
    ):
        errors.append("Минимальный состав не может быть больше максимального.")

    duration = data.get("duration_min")
    if "duration_min" not in skip:
        if duration is None:
            errors.append("Выберите длительность занятия.")
        elif duration not in LESSON_DURATIONS:
            errors.append("Длительность занятия — из списка допустимых значений.")

    lessons = data.get("lessons_per_week")
    if "lessons_per_week" not in skip:
        if lessons is None:
            errors.append("Укажите число занятий в неделю.")
        elif not MIN_LESSONS_PER_WEEK <= lessons <= MAX_LESSONS_PER_WEEK:
            errors.append(
                f"Занятий в неделю — от {MIN_LESSONS_PER_WEEK} "
                f"до {MAX_LESSONS_PER_WEEK}."
            )

    return errors


def parse_draft_form(form: Mapping) -> tuple[dict, list[str]]:
    """Разбирает и проверяет форму создания/редактирования черновика.

    Возвращает `(данные, ошибки)`. Целые поля приходят строками; пустое
    значение — `None` (отдельная ошибка «укажите…»), мусор — тоже ошибка
    разбора, а не тихое обнуление.
    """
    errors: list[str] = []

    data = {
        "name": text_value(form, "name"),
        "min_members": int_or_none(text_value(form, "min_members")),
        "max_members": int_or_none(text_value(form, "max_members")),
        "duration_min": int_or_none(text_value(form, "duration_min")),
        "lessons_per_week": int_or_none(text_value(form, "lessons_per_week")),
    }

    # Непустой мусор получает своё сообщение «… — целое число», и правило
    # поля больше не проверяется: иначе «abc» дал бы и «укажите число».
    garbage: set[str] = set()
    for key, label in (
        ("min_members", "Минимальный состав"),
        ("max_members", "Максимальный состав"),
        ("duration_min", "Длительность занятия"),
        ("lessons_per_week", "Занятий в неделю"),
    ):
        raw = text_value(form, key)
        if raw and data[key] is None:
            errors.append(f"{label} — целое число.")
            garbage.add(key)

    errors.extend(validate_draft_data(data, skip=frozenset(garbage)))

    # Одинаковые сообщения (например, от дублирующихся проверок) не повторяем.
    unique: list[str] = []
    for message in errors:
        if message not in unique:
            unique.append(message)
    return data, unique
