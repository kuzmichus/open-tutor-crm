"""Отображение черновика расписания: подписи параметров и интервалов.

Чистые функции без БД и HTTP (как `group/services/presentation.py`):
принимают значения модели и возвращают строки для шаблона. Бизнес-правила
живут в других сервисах модуля — здесь только формат.

Форматы:

- параметры черновика — «60 мин · 2 р/нед · мин. 2–макс. 10»;
- счётчик учеников — «3 ученика (мин. 2, макс. 4)»;
- интервал — «Пн, 16:00–18:00».
"""

from app.common.services.plural import plural
from app.common.services.weekdays import WEEKDAY_LABELS


def format_minutes(value: int) -> str:
    """Минуты от полуночи → «16:05» (двузначные часы и минуты)."""
    hours, minutes = divmod(value, 60)
    return f"{hours:02d}:{minutes:02d}"


def weekday_label(weekday: int | None) -> str:
    """Короткая подпись дня недели: «Пн»; вне диапазона — пустая строка."""
    if weekday is None or not 0 <= weekday < len(WEEKDAY_LABELS):
        return ""
    return WEEKDAY_LABELS[weekday]


def interval_label(interval) -> str:
    """Интервал одной строкой: «Пн, 16:00–18:00»."""
    return (
        f"{weekday_label(interval.weekday)}, "
        f"{format_minutes(interval.start_min)}–"
        f"{format_minutes(interval.end_min)}"
    )


def window_label(window) -> str:
    """Предложенное окно одной строкой: «Пн, 18:00–19:00».

    У `PlannedWindow` те же поля, что у интервала черновика, поэтому формат
    один: длительность занятия видна в строке параметров шапки, а ширина
    дня — внутренняя метрика ранжирования и в подпись не входит.
    """
    return interval_label(window)


def params_label(draft) -> str:
    """Строка параметров карточки: «60 мин · 2 р/нед · мин. 2–макс. 10»."""
    return (
        f"{draft.duration_min} мин · {draft.lessons_per_week} р/нед · "
        f"мин. {draft.min_members}–макс. {draft.max_members}"
    )


def members_label(count: int, draft) -> str:
    """Счётчик учеников: «3 ученика (мин. 2, макс. 4)»."""
    word = plural(count, "ученик", "ученика", "учеников")
    return (
        f"{count} {word} "
        f"(мин. {draft.min_members}, макс. {draft.max_members})"
    )


def register_template_helpers() -> None:
    """Регистрирует функции отображения в общем Jinja-окружении."""
    from app.templating import templates

    templates.env.globals.update(
        schedule_params_label=params_label,
        schedule_members_label=members_label,
        schedule_interval_label=interval_label,
        schedule_window_label=window_label,
        schedule_weekday_label=weekday_label,
        schedule_weekdays=WEEKDAY_LABELS,
        schedule_time=format_minutes,
    )
