"""Параметры авторазбиения черновика расписания (TOCRM-84).

Чистый контракт без БД: значения берутся из сохранённого черновика.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class SplitParams:
    """Параметры подбора: границы состава, число занятий и длительность."""

    min_members: int
    max_members: int
    lessons_per_week: int
    duration_min: int
