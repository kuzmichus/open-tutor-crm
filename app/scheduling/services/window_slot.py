"""Строка каталога окон волны черновика расписания (TOCRM-79).

Строка — не слот серии, а *свободное окно дня недели*, внутри которого
занятие можно поставить на любой позиции с шагом 5 минут. Поэтому у неё
две пары границ: само окно (`window_*`) и допустимые позиции занятия
(`first_*`/`last_*`).

`date` — ближайшая дата горизонта, по которой посчитаны соседи: занятость
соседних уроков в разные недели разная, а строка каталога одна на окно
дня недели. Красные зоны (`red_lead_min`/`red_tail_min`) равны 15 только
там, где окно примыкает к уроку, а не к краю рабочего дня.
"""

from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class WindowSlot:
    """Свободное окно дня недели с позициями занятия и красными зонами.

    `frozen` — строка каталога одинаково используется рендером и проверкой
    POST: вызывающая сторона не должна подменять границы окна.
    """

    weekday: int
    date: date
    window_start_min: int
    window_end_min: int
    first_start_min: int
    last_start_min: int
    red_lead_min: int
    red_tail_min: int
    has_neighbor_before: bool
    has_neighbor_after: bool
