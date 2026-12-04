"""Причина исключения ученика из предложенной группы (TOCRM-84).

Ключ машинный, подпись для шаблона живёт в `presentation.py`.
"""

from dataclasses import dataclass

# Первые пять стадий считает адаптер (`split_data`), последнюю — чистый
# движок по выбранным слотам группы.
NO_INTERVALS = "no-intervals"
NO_WORKDAY_WINDOW = "no-workday-window"
WINDOW_TOO_SHORT = "window-too-short"
ALL_DATES_UNAVAILABLE = "all-dates-unavailable"
ALL_WINDOWS_BUSY = "all-windows-busy"
NO_COMMON_TIME = "no-common-time"

EXCLUSION_REASONS = (
    NO_INTERVALS,
    NO_WORKDAY_WINDOW,
    WINDOW_TOO_SHORT,
    ALL_DATES_UNAVAILABLE,
    ALL_WINDOWS_BUSY,
    NO_COMMON_TIME,
)


@dataclass(frozen=True)
class SplitExclusion:
    """Ученик, не вошедший в группу, и ключ причины."""

    student_id: str
    reason: str
