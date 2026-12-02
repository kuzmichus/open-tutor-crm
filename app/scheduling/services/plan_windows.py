"""Чистый подбор недельных окон: без БД и HTTP (TOCRM-81).

Вход — свободные окна по датам горизонта, длительность занятия и число
занятий в неделю; выход — один детерминированный набор слотов. Алгоритм
намеренно не знает про черновик, репетитора и занятость: адаптер
`availability.plan_windows(db, draft)` собирает для него данные.

Почему полный перебор: дней недели не больше семи, занятий не больше
семи, сочетаний — не больше 35. Жадный выбор «самый широкий день, потом
следующий» не даёт точного оптимума равномерности: два широких дня подряд
могут проиграть чуть более узкому, но равномерному набору.

Сетка 15 минут глобальная (кратна 15 от полуночи), а не от начала окна:
иначе окно с 16:10 давало бы 16:10, 16:25, … и слоты не совпадали бы с
сеткой календаря.
"""

from collections.abc import Mapping, Sequence
from datetime import date
from itertools import combinations

from app.scheduling.services.planned_window import PlannedWindow

# Шаг сетки начала занятия и длина недели: сетка глобальная, неделя замкнута.
QUANTUM_MIN = 15
WEEKDAYS = 7
MINUTES_PER_DAY = 24 * 60


def _ceil_to_quantum(minute: int) -> int:
    """Ближайшая сетка 15 минут не раньше `minute`."""
    return -(-minute // QUANTUM_MIN) * QUANTUM_MIN


def merge_intervals(windows: Sequence[tuple[int, int]]) -> list[tuple[int, int]]:
    """Объединяет пересекающиеся и соприкасающиеся отрезки одной даты.

    Без объединения ширина дня задвоила бы общие минуты: интервалы
    черновика пересекаются осознанно (правило «пересечения разрешены»).
    """
    merged: list[tuple[int, int]] = []
    for start, end in sorted(windows):
        if end <= start:
            continue
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def _starts_in_windows(
    windows: Sequence[tuple[int, int]], duration_min: int
) -> set[int]:
    """Допустимые начала на сетке, помещающиеся целиком в окна одной даты."""
    starts: set[int] = set()
    for start, end in windows:
        moment = _ceil_to_quantum(start)
        while moment + duration_min <= end:
            starts.add(moment)
            moment += QUANTUM_MIN
    return starts


def _circular_distances(weekdays: Sequence[int]) -> tuple[int, ...]:
    """Расстояния между занятиями по кругу, отсортированные по возрастанию.

    Неделя замкнута: разрыв Пт→Пн равен 3, а не 4. Для одного занятия
    расстояние до самого себя по кругу — полная неделя (7), иначе минимум
    расстояний был бы нулём и равномерность теряла смысл.
    """
    ordered = sorted(weekdays)
    if len(ordered) <= 1:
        return (WEEKDAYS,)
    distances = [
        ordered[index + 1] - ordered[index]
        for index in range(len(ordered) - 1)
    ]
    distances.append(ordered[0] + WEEKDAYS - ordered[-1])
    return tuple(sorted(distances))


def _score(combo: Sequence[tuple[int, int, int]]) -> tuple:
    """Ключ выбора набора для `min`: все критерии — «меньше лучше».

    Ширина и расстояния инвертируются отрицанием, потому что сравнивать
    нужно «больше лучше». Время и пары `(weekday, start_min)` берутся как
    есть: меньшее время и меньший день выигрывают.
    """
    weekdays = [weekday for weekday, _, _ in combo]
    starts = sorted(start_min for _, start_min, _ in combo)
    width_sum = sum(width for _, _, width in combo)
    distances = _circular_distances(weekdays)
    pairs = tuple(sorted((weekday, start_min) for weekday, start_min, _ in combo))
    return (
        -width_sum,
        tuple(-distance for distance in distances),
        tuple(starts),
        pairs,
    )


def plan_windows(
    free_by_date: Mapping[date, Sequence[tuple[int, int]]],
    duration_min: int,
    lessons_per_week: int,
) -> list[PlannedWindow]:
    """Один лучший набор недельных слотов по свободным окнам горизонта.

    `free_by_date` — локальные даты горизонта и их свободные полуинтервалы
    минут от полуночи. Даты без ключа (недоступность) не участвуют; дата
    с пустым списком окна не даёт. Ширина дня — сумма длин всех его окон
    по всем датам; начало — самое раннее время на сетке, помещающееся
    хотя бы на одной дате этого дня недели.

    Возвращает слоты в порядке `(weekday, start_min)`; пустой список —
    единый исход, когда кандидатов нет.
    """
    by_weekday: dict[int, list[Sequence[tuple[int, int]]]] = {}
    for day, windows in free_by_date.items():
        by_weekday.setdefault(day.weekday(), []).append(merge_intervals(windows))

    candidates: list[tuple[int, int, int]] = []
    for weekday in sorted(by_weekday):
        day_windows = by_weekday[weekday]
        width = sum(
            end - start for windows in day_windows for start, end in windows
        )
        starts: set[int] = set()
        for windows in day_windows:
            starts.update(_starts_in_windows(windows, duration_min))
        if not starts:
            continue
        candidates.append((weekday, min(starts), width))

    if not candidates or lessons_per_week <= 0:
        return []

    size = min(lessons_per_week, len(candidates))
    best = min(combinations(candidates, size), key=_score)
    return [
        PlannedWindow(
            weekday=weekday,
            start_min=start_min,
            end_min=start_min + duration_min,
            width_min=width,
        )
        for weekday, start_min, width in sorted(best)
    ]
