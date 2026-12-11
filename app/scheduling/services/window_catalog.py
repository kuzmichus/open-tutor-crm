"""Каталог окон волны черновика расписания: чистый сервис (TOCRM-79).

Вход — свободные окна по датам горизонта, занятость уроков по тем же датам
и длительность занятия; выход — строки каталога `WindowSlot` в порядке
`(weekday, start_min)`. Ни БД, ни HTTP: адаптер (`plan_view`) собирает
данные, а POST создания подгруппы вызывает ту же функцию, поэтому экран и
сервер не расходятся в правиле «окно → допустимые позиции».

Правила каталога:

- одна строка — одно свободное окно дня недели, куда занятие помещается
  целиком; окна короче занятия в каталог не попадают;
- строка относится к **ближайшей** дате горизонта, на которой это окно
  свободно: подпись дня не размножается по четырём датам, а занятость
  соседей берётся с одной достоверной даты;
- позиция занятия двигается по глобальной сетке 5 минут от полуночи, а не
  от начала окна: иначе окно с 16:10 давало бы 16:10, 16:15, …;
- красная зона — 15 минут у края окна, который примыкает к уроку.
"""

from collections.abc import Mapping, Sequence
from datetime import date

from app.scheduling.services.window_slot import WindowSlot

# Шаг позиции занятия в каталоге. Сетка глобальная (как 15 минут у движка):
# окно с 16:10 не должно давать 16:10, 16:15, …
QUANTUM_MIN = 5

# Ширина красной зоны у соседнего занятия (требование «Зона 15 минут»).
RED_ZONE_MIN = 15

Span = tuple[int, int]


def _ceil_to_grid(minute: int) -> int:
    """Ближайшая сетка 5 минут не раньше `minute`."""
    return -(-minute // QUANTUM_MIN) * QUANTUM_MIN


def _floor_to_grid(minute: int) -> int:
    """Ближайшая сетка 5 минут не позже `minute`."""
    return (minute // QUANTUM_MIN) * QUANTUM_MIN


def _touches_lesson_end(busy: Sequence[Span], moment: int) -> bool:
    """Заканчивается ли на `moment` хоть один урок этой даты."""
    return any(end == moment for _, end in busy)


def _touches_lesson_start(busy: Sequence[Span], moment: int) -> bool:
    """Начинается ли на `moment` хоть один урок этой даты."""
    return any(start == moment for start, _ in busy)


def _row(
    weekday: int,
    day: date,
    window: Span,
    busy: Sequence[Span],
    duration_min: int,
) -> WindowSlot | None:
    """Строка каталога для окна `day` либо None (занятие не помещается).

    `last_start_min` — последняя позиция на сетке, при которой занятие ещё
    целиком помещается в окно. Если такая позиция раньше первой, окно
    короче занятия и строки нет.
    """
    start, end = window
    first = _ceil_to_grid(start)
    last = _floor_to_grid(end - duration_min)
    if last < first:
        return None
    neighbor_before = _touches_lesson_end(busy, start)
    neighbor_after = _touches_lesson_start(busy, end)
    return WindowSlot(
        weekday=weekday,
        date=day,
        window_start_min=start,
        window_end_min=end,
        first_start_min=first,
        last_start_min=last,
        red_lead_min=RED_ZONE_MIN if neighbor_before else 0,
        red_tail_min=RED_ZONE_MIN if neighbor_after else 0,
        has_neighbor_before=neighbor_before,
        has_neighbor_after=neighbor_after,
    )


def build_catalog(
    free_by_date: Mapping[date, Sequence[Span]],
    busy_by_date: Mapping[date, Sequence[Span]],
    duration_min: int,
) -> list[WindowSlot]:
    """Строки каталога окон: одна на окно дня недели, ближайшая дата.

    `free_by_date` — свободные окна по локальным датам горизонта (после
    недоступности и занятости), `busy_by_date` — занятость уроков по тем же
    датам. Для дня недели берётся первая по возрастанию дата, где есть
    хотя бы одно окно нужной длины; окна остальных дат этого дня строк не
    добавляют.
    """
    dates_by_weekday: dict[int, list[date]] = {}
    for day in sorted(free_by_date):
        dates_by_weekday.setdefault(day.weekday(), []).append(day)

    rows: list[WindowSlot] = []
    for weekday in sorted(dates_by_weekday):
        for day in dates_by_weekday[weekday]:
            busy = busy_by_date.get(day, ())
            day_rows = [
                row
                for window in sorted(free_by_date[day])
                if (row := _row(weekday, day, window, busy, duration_min))
                is not None
            ]
            if day_rows:
                rows.extend(day_rows)
                break
    rows.sort(key=lambda row: (row.weekday, row.window_start_min))
    return rows


def allowed_starts(rows: Sequence[WindowSlot], weekday: int) -> set[int]:
    """Допустимые позиции занятия во всех окнах дня недели."""
    return {
        position
        for row in rows
        if row.weekday == weekday
        for position in range(
            row.first_start_min, row.last_start_min + 1, QUANTUM_MIN
        )
    }


def selection_allowed(
    rows: Sequence[WindowSlot],
    slots: Sequence[tuple[int, int]],
    lessons_per_week: int,
) -> bool:
    """Допустим ли присланный набор слотов по каталогу волны.

    Проверки: число слотов равно `lessons_per_week`; у каждого слота есть
    строка его дня недели, и старт входит в позиции этой строки; дни
    недели не повторяются (одно окно на день — выбор позиции, а не второе
    занятие). Пересечение слотов следует из этих правил: у слотов разных
    дней недели общих минут не бывает.
    """
    if len(slots) != lessons_per_week:
        return False
    weekdays = [weekday for weekday, _ in slots]
    if len(set(weekdays)) != len(weekdays):
        return False
    for weekday, start_min in slots:
        if start_min not in allowed_starts(rows, weekday):
            return False
    return True
