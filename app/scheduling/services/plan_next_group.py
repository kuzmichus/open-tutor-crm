"""Чистое авторазбиение состава черновика на группы (TOCRM-84).

Вход — параметры черновика, упорядоченный список пригодных учеников и
два словаря доступности:

- `templates_by_member` — объединённые интервалы каждого ученика по дням
  недели, обрезанные рабочим днём (без недоступности и занятости);
- `free_by_member_by_date` — свободные окна по датам горизонта после
  вычета недоступности и занятости репетитора.

Движок не знает про БД и HTTP. Внутри используется существующий
`plan_windows` без изменений: для подгруппы ему передаётся пересечение
свободных окон её участников.

Пересечения по подмножествам строятся инкрементально с мемоизацией по
`frozenset` student id: при 12 пригодных перебирается не более 4095
подмножеств, и каждое пересечение считается один раз.
"""

from datetime import date
from itertools import combinations
from math import ceil

from app.scheduling.services.plan_windows import plan_windows
from app.scheduling.services.planned_window import PlannedWindow
from app.scheduling.services.split_exclusion import (
    NO_COMMON_TIME,
    SplitExclusion,
)
from app.scheduling.services.split_params import SplitParams
from app.scheduling.services.split_plan import (
    LIMIT_FEW,
    LIMIT_SMALL_WEEK,
    LIMIT_TINY,
    SplitPlan,
)

# Порог полного перебора: до 12 пригодных включительно.
FULL_SEARCH_LIMIT = 12

# Предел авторазбиения по пригодным ученикам.
MAX_ELIGIBLE = 20

Span = tuple[int, int]
FreeByDate = dict[date, tuple[Span, ...]]
TemplateByDay = dict[int, tuple[Span, ...]]


def _intersect_spans(first: list[Span], second: list[Span]) -> list[Span]:
    """Пересечение двух отсортированных списков полуинтервалов."""
    result: list[Span] = []
    i = j = 0
    while i < len(first) and j < len(second):
        start = max(first[i][0], second[j][0])
        end = min(first[i][1], second[j][1])
        if start < end:
            result.append((start, end))
        if first[i][1] <= second[j][1]:
            i += 1
        else:
            j += 1
    return result


def _intersect_free(first: FreeByDate, second: FreeByDate) -> FreeByDate:
    """Пересечение свободных окон двух учеников по общим датам."""
    result: FreeByDate = {}
    for day in first.keys() & second.keys():
        common = _intersect_spans(list(first[day]), list(second[day]))
        if common:
            result[day] = tuple(common)
    return result


def _intersect_template(
    first: TemplateByDay, second: TemplateByDay
) -> TemplateByDay:
    """Пересечение недельных шаблонов двух учеников по общим дням."""
    result: TemplateByDay = {}
    for weekday in first.keys() & second.keys():
        common = _intersect_spans(list(first[weekday]), list(second[weekday]))
        if common:
            result[weekday] = tuple(common)
    return result


def _template_width(template: TemplateByDay) -> int:
    """Ширина шаблона: сумма минут пересечения по всем дням недели."""
    return sum(
        end - start
        for spans in template.values()
        for start, end in spans
    )


def _remainder_divisible(remaining: int, minimum: int, maximum: int) -> bool:
    """Делим ли остаток на группы в `[minimum, maximum]`.

    `R = 0` делим; иначе существует `k >= 1` с `k*min <= R <= k*max`,
    что эквивалентно `ceil(R/max) <= floor(R/min)`.
    """
    if remaining == 0:
        return True
    return ceil(remaining / maximum) <= remaining // minimum


def _fits(windows: tuple[Span, ...], start: int, end: int) -> bool:
    """Помещается ли слот целиком в одно из свободных окон даты."""
    return any(window_start <= start and end <= window_end for window_start, window_end in windows)


def plan_next_group(
    params: SplitParams,
    members: list[str] | tuple[str, ...],
    templates_by_member: dict[str, TemplateByDay],
    free_by_member_by_date: dict[str, FreeByDate],
) -> SplitPlan:
    """Одна итерация: лучшая подгруппа, её слоты и остаток.

    `members` — пригодные ученики в порядке панели. Ученики без свободных
    окон отбрасываются как непригодные: причины первых стадий считает
    адаптер и объединяет с результатом на границе модуля.
    """
    order = {student_id: index for index, student_id in enumerate(members)}
    eligible = [
        student_id
        for student_id in members
        if free_by_member_by_date.get(student_id)
    ]
    if not eligible:
        return SplitPlan(terminal=True)

    member_free: dict[str, FreeByDate] = {
        student_id: free_by_member_by_date.get(student_id, {})
        for student_id in eligible
    }
    member_template: dict[str, TemplateByDay] = {
        student_id: templates_by_member.get(student_id, {})
        for student_id in eligible
    }

    free_cache: dict[frozenset[str], FreeByDate] = {}
    template_cache: dict[frozenset[str], TemplateByDay] = {}
    slots_cache: dict[frozenset[str], tuple[PlannedWindow, ...]] = {}

    def free_for(subset: frozenset[str]) -> FreeByDate:
        if subset in free_cache:
            return free_cache[subset]
        if not subset:
            free_cache[subset] = {}
            return {}
        if len(subset) == 1:
            student_id = next(iter(subset))
            free_cache[subset] = member_free[student_id]
            return free_cache[subset]
        student_id = min(subset, key=lambda value: order[value])
        rest = subset - {student_id}
        free_cache[subset] = _intersect_free(free_for(rest), member_free[student_id])
        return free_cache[subset]

    def template_for(subset: frozenset[str]) -> TemplateByDay:
        if subset in template_cache:
            return template_cache[subset]
        if not subset:
            template_cache[subset] = {}
            return {}
        if len(subset) == 1:
            student_id = next(iter(subset))
            template_cache[subset] = member_template[student_id]
            return template_cache[subset]
        student_id = min(subset, key=lambda value: order[value])
        rest = subset - {student_id}
        template_cache[subset] = _intersect_template(
            template_for(rest), member_template[student_id]
        )
        return template_cache[subset]

    def slots_for(subset: frozenset[str]) -> tuple[PlannedWindow, ...]:
        if subset not in slots_cache:
            slots_cache[subset] = tuple(
                plan_windows(
                    free_for(subset),
                    params.duration_min,
                    params.lessons_per_week,
                )
            )
        return slots_cache[subset]

    # Полезная ширина — сумма свободных минут по всем датам горизонта.
    useful_width = {
        student_id: sum(
            end - start
            for windows in member_free[student_id].values()
            for start, end in windows
        )
        for student_id in eligible
    }
    # Ранги узкости строго различны: равенство ширины разрешает порядок панели.
    by_width = sorted(eligible, key=lambda value: (useful_width[value], order[value]))
    ranks = {
        student_id: rank for rank, student_id in enumerate(by_width, start=1)
    }

    def panel_order(subset: frozenset[str]) -> tuple[int, ...]:
        return tuple(sorted(order[student_id] for student_id in subset))

    def rank_tuple(subset: frozenset[str]) -> tuple[int, ...]:
        return tuple(sorted(ranks[student_id] for student_id in subset))

    def full_key(subset: frozenset[str], slots: tuple[PlannedWindow, ...]) -> tuple:
        remaining = len(eligible) - len(subset)
        return (
            -int(_remainder_divisible(remaining, params.min_members, params.max_members)),
            -len(subset),
            rank_tuple(subset),
            -_template_width(template_for(subset)),
            panel_order(subset),
        )

    def partial_key(
        subset: frozenset[str], slots: tuple[PlannedWindow, ...]
    ) -> tuple:
        return (
            -len(slots),
            -len(subset),
            rank_tuple(subset),
            -_template_width(template_for(subset)),
            panel_order(subset),
        )

    best_full: tuple[frozenset[str], tuple[PlannedWindow, ...]] | None = None
    best_full_key: tuple | None = None
    best_partial: tuple[frozenset[str], tuple[PlannedWindow, ...]] | None = None
    best_partial_key: tuple | None = None

    def consider(subset: frozenset[str]) -> None:
        nonlocal best_full, best_full_key, best_partial, best_partial_key
        slots = slots_for(subset)
        if not slots:
            return
        if len(slots) == params.lessons_per_week:
            key = full_key(subset, slots)
            if best_full_key is None or key < best_full_key:
                best_full, best_full_key = (subset, slots), key
        else:
            key = partial_key(subset, slots)
            if best_partial_key is None or key < best_partial_key:
                best_partial, best_partial_key = (subset, slots), key

    def heuristic_subset(size: int, *, floor: int) -> frozenset[str] | None:
        """Префикс самых узких; пустой шаблон — убрать самого широкого.

        Это ограниченная эвристика §5.3, а не полный перебор: она не
        обещает найти каждый существующий вариант.
        """
        if size > len(eligible):
            return None
        ordered = sorted(eligible, key=lambda value: (useful_width[value], order[value]))
        subset = set(ordered[:size])
        while subset and not template_for(frozenset(subset)):
            if len(subset) <= floor:
                return None
            widest = max(
                subset, key=lambda value: (useful_width[value], order[value])
            )
            subset.remove(widest)
        if not subset:
            return None
        return frozenset(subset)

    # Полный перебор или префиксная эвристика по размеру.
    max_size = min(params.max_members, len(eligible))
    seen: set[frozenset[str]] = set()
    if len(eligible) <= FULL_SEARCH_LIMIT:
        for size in range(params.min_members, max_size + 1):
            for combo in combinations(eligible, size):
                subset = frozenset(combo)
                seen.add(subset)
                consider(subset)
    else:
        for size in range(max_size, params.min_members - 1, -1):
            subset = heuristic_subset(size, floor=params.min_members)
            if subset is None or subset in seen:
                continue
            seen.add(subset)
            consider(subset)

    if best_full is not None:
        subset, slots = best_full
        return _chosen_plan(
            eligible, subset, slots, params, member_free, order, full_week=True
        )
    if best_partial is not None:
        subset, slots = best_partial
        return _chosen_plan(
            eligible, subset, slots, params, member_free, order, full_week=False
        )

    # Диагностика подгрупп меньше минимума: только когда допустимых
    # кандидатов со слотами нет. Такие подгруппы никогда не создаются.
    best_small_full: tuple[frozenset[str], tuple[PlannedWindow, ...]] | None = None
    best_small_full_key: tuple | None = None
    best_tiny: tuple[frozenset[str], tuple[PlannedWindow, ...]] | None = None
    best_tiny_key: tuple | None = None

    def consider_diagnostic(subset: frozenset[str]) -> None:
        nonlocal best_small_full, best_small_full_key, best_tiny, best_tiny_key
        slots = slots_for(subset)
        if not slots:
            return
        if len(slots) == params.lessons_per_week:
            key = full_key(subset, slots)
            if best_small_full_key is None or key < best_small_full_key:
                best_small_full, best_small_full_key = (subset, slots), key
        else:
            key = partial_key(subset, slots)
            if best_tiny_key is None or key < best_tiny_key:
                best_tiny, best_tiny_key = (subset, slots), key

    for size in range(params.min_members - 1, 0, -1):
        if len(eligible) <= FULL_SEARCH_LIMIT:
            for combo in combinations(eligible, size):
                consider_diagnostic(frozenset(combo))
        else:
            subset = heuristic_subset(size, floor=1)
            if subset is not None:
                consider_diagnostic(subset)

    if best_small_full is not None:
        subset, slots = best_small_full
        return _chosen_plan(
            eligible,
            subset,
            slots,
            params,
            member_free,
            order,
            full_week=True,
            terminal=True,
            limit_reason=LIMIT_SMALL_WEEK,
        )
    if best_tiny is not None:
        subset, slots = best_tiny
        return _chosen_plan(
            eligible,
            subset,
            slots,
            params,
            member_free,
            order,
            full_week=False,
            terminal=True,
            limit_reason=LIMIT_TINY,
        )
    return SplitPlan(terminal=True, remaining=tuple(eligible))


def _chosen_plan(
    eligible: list[str],
    subset: frozenset[str],
    slots: tuple[PlannedWindow, ...],
    params: SplitParams,
    member_free: dict[str, FreeByDate],
    order: dict[str, int],
    *,
    full_week: bool,
    terminal: bool = False,
    limit_reason: str | None = None,
) -> SplitPlan:
    """Собирает результат по выбранной подгруппе и её слотам."""
    member_ids = tuple(sorted(subset, key=lambda value: order[value]))
    remaining = tuple(
        student_id for student_id in eligible if student_id not in subset
    )
    excluded = tuple(
        SplitExclusion(student_id, NO_COMMON_TIME)
        for student_id in eligible
        if student_id not in subset
        and not _has_common_time(
            student_id, slots, member_free, params.duration_min
        )
    )
    below_min = len(eligible) < params.min_members
    return SplitPlan(
        member_ids=member_ids,
        slots=slots,
        excluded=excluded,
        remaining=remaining,
        full_week=full_week,
        below_min=below_min,
        terminal=terminal,
        limit_reason=limit_reason,
    )


def _has_common_time(
    student_id: str,
    slots: tuple[PlannedWindow, ...],
    member_free: dict[str, FreeByDate],
    duration_min: int,
) -> bool:
    """Свободен ли ученик хотя бы на одной дате каждого слота группы."""
    free = member_free.get(student_id, {})
    for slot in slots:
        if not any(
            day.weekday() == slot.weekday
            and _fits(windows, slot.start_min, slot.start_min + duration_min)
            for day, windows in free.items()
        ):
            return False
    return True
