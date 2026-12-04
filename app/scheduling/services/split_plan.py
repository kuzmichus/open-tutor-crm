"""Результат чистого авторазбиения (TOCRM-84).

`member_ids` идут в порядке панели «Ученики», `slots` — в порядке
`(weekday, start_min)`. Флаги описывают исход, `limit_reason` уточняет
терминальные предпросмотры `split-limited`.
"""

from dataclasses import dataclass

from app.scheduling.services.planned_window import PlannedWindow
from app.scheduling.services.split_exclusion import SplitExclusion

# Причины терминального предпросмотра без кнопки создания.
LIMIT_FEW = "few"
LIMIT_SMALL_WEEK = "small-week"
LIMIT_TINY = "tiny"


@dataclass(frozen=True)
class SplitPlan:
    """Одна итерация авторазбиения: группа, слоты, исключения и остаток."""

    member_ids: tuple[str, ...] = ()
    slots: tuple[PlannedWindow, ...] = ()
    excluded: tuple[SplitExclusion, ...] = ()
    remaining: tuple[str, ...] = ()
    full_week: bool = False
    below_min: bool = False
    terminal: bool = False
    limit_reason: str | None = None

    def merged_excluded(
        self, stage_excluded: tuple[SplitExclusion, ...]
    ) -> tuple[SplitExclusion, ...]:
        """Стадийные причины адаптера + `no-common-time` движка.

        Дубли по ученику не возникают: движок строит `no-common-time`
        только для пригодных, а адаптер — только для непригодных.
        """
        return tuple(stage_excluded) + self.excluded
