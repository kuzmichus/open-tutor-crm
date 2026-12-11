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

# Подпись горизонта: она объясняет, какие недели проверены.
HORIZON_LABEL = "4 недели со следующего понедельника"

INITIAL_HINT = "Нажмите «Подобрать окна», чтобы увидеть варианты"
NO_INTERVALS_MESSAGE = "Сначала добавьте интервалы доступности"
NO_WINDOWS_MESSAGE = (
    "Окон не нашлось — ослабьте интервалы или расширьте рабочее время"
)
BAD_WORKDAY_MESSAGE = (
    "Проверьте настройки рабочего дня: начало не раньше конца"
)
EMPTY_DRAFT_MESSAGE = "В черновике нет учеников"
DONE_MESSAGE = "Все ученики распределены по группам"
TERMINAL_HINT = (
    "Дальше авторазбиение не продвинется: исправьте интервалы или параметры"
)
SPLIT_ERROR_MESSAGE = (
    "Состав или окна изменились — проверьте предложение ещё раз"
)
# Устаревшая вкладка: быстрая кнопка удаления пустого черновика, а состав
# уже пополнили. Удаление отменено, черновик цел.
STALE_DELETE_MESSAGE = (
    "Черновик больше не пуст — удаление отменено. Проверьте состав и "
    "удалите черновик обычной кнопкой."
)

# Подписи причин исключения (ключи — `split_exclusion`).
EXCLUSION_REASON_LABELS = {
    "no-intervals": "нет интервалов доступности",
    "no-workday-window": "нет окна в рабочее время",
    "window-too-short": "окно короче длительности занятия",
    "all-dates-unavailable": "все даты закрыты недоступностью",
    "all-windows-busy": "все свободные окна заняты уроками",
    "no-common-time": "нет общего времени со всеми занятиями группы",
}


def exclusion_reason_label(reason: str) -> str:
    """Подпись причины исключения; неизвестный ключ — как есть."""
    return EXCLUSION_REASON_LABELS.get(reason, reason)


def shortfall_label(found: int, needed: int) -> str:
    """Строка неполного набора: «Найдено 2 из 3 занятий в неделю».

    После «из N» существительное стоит в родительном падеже: «из 1 занятия»,
    «из 2 занятий», «из 21 занятия». Поэтому в `plural` передаются формы
    родительного падежа, а не именительного («занятие» дало бы «из 3 занятия»).
    """
    word = plural(needed, "занятия", "занятий", "занятий")
    return f"Найдено {found} из {needed} {word} в неделю"


def coverage_label(in_group: int, total: int) -> str:
    """Строка охвата: «В эту группу могут ходить 2 из 5»."""
    return f"В эту группу могут ходить {in_group} из {total}"


def remaining_label(count: int) -> str:
    """Строка остатка: «Остались на следующую группу: 2»."""
    return f"Остались на следующую группу: {count}"


def below_min_message(min_members: int) -> str:
    """Сообщение состояния `below-min`."""
    return (
        "В черновике меньше учеников, чем минимум группы "
        f"(нужно {min_members})"
    )


def too_many_message(count: int) -> str:
    """Сообщение состояния `too-many`."""
    return (
        "Слишком много учеников с подходящей доступностью: "
        f"{count}. Авторазбиение поддерживает до 20"
    )


def limit_message(reason: str, count: int, min_members: int) -> str:
    """Сообщение терминального предпросмотра `split-limited`."""
    if reason == "small-week":
        return (
            f"Полная неделя есть только у {count} < {min_members} учеников: "
            "добавьте учеников или ослабьте интервалы"
        )
    if reason == "tiny":
        return (
            "Ни одна группа нужного размера не набирает занятий: "
            f"подходящих {count} < {min_members}"
        )
    return (
        "Подходящих учеников меньше, чем минимум группы "
        f"(нужно {min_members})"
    )


def terminal_empty_message(count: int) -> str:
    """Сообщение `split-terminal`, когда пригодных нет."""
    return (
        "Все ученики с доступностью распределены; остались "
        f"{count} без подходящих окон"
    )


TERMINAL_NO_SLOTS_MESSAGE = "Ни одно подмножество не дало ни одного слота"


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


# Подсказки каталога окон (TOCRM-79). Текст красной зоны живёт здесь, а не
# в JS: клиент только подставляет число минут в готовую формулировку.
RED_ZONE_HINT = "У края окна соседнее занятие — первые или последние 15 минут"
NEIGHBOR_DISTANCE_TEMPLATE = "До соседнего занятия {minutes} мин"
NEIGHBOR_TOUCH_LABEL = "Занятие вплотную к соседнему"


def catalog_slot_label(weekday: int, start_min: int, duration_min: int) -> str:
    """Строка каталога по позиции занятия: «Пн, 14:00–15:00»."""
    return (
        f"{weekday_label(weekday)}, {format_minutes(start_min)}–"
        f"{format_minutes(start_min + duration_min)}"
    )


def catalog_window_note(row, duration_min: int) -> str:
    """Подпись широкого окна: «окно с 14:00 до 16:00».

    Окно, равное занятию, подписи не получает: позиция в нём одна, и
    строка уже подписана временем занятия.
    """
    if row.window_end_min - row.window_start_min <= duration_min:
        return ""
    return (
        f"окно с {format_minutes(row.window_start_min)} "
        f"до {format_minutes(row.window_end_min)}"
    )


def neighbor_note(row) -> str:
    """Статичная подсказка о красной зоне: работает и без скриптов."""
    if not (row.has_neighbor_before or row.has_neighbor_after):
        return ""
    return RED_ZONE_HINT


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
        schedule_catalog_slot_label=catalog_slot_label,
        schedule_catalog_window_note=catalog_window_note,
        schedule_neighbor_note=neighbor_note,
        schedule_neighbor_distance=NEIGHBOR_DISTANCE_TEMPLATE,
        schedule_neighbor_touch=NEIGHBOR_TOUCH_LABEL,
        schedule_weekday_label=weekday_label,
        schedule_weekdays=WEEKDAY_LABELS,
        schedule_time=format_minutes,
        schedule_shortfall=shortfall_label,
        schedule_coverage=coverage_label,
        schedule_remaining=remaining_label,
        schedule_exclusion_reason=exclusion_reason_label,
    )
