"""Контекст секции «Предложенные окна» на странице черновика.

Собирает состояние партиала `_windows.html` для обоих путей: партиала
`/windows` и полной страницы с `?run=1`. Движок вызывается только по
явному запуску (`run=True`); без него секция показывает начальную
подсказку, не читая интервалы и не считая окна.

Одна итерация авторазбиения (TOCRM-84) — один снимок `split_data`:
одиночный план, пригодность, причины и предложенная подгруппа считаются
по одним и тем же данным, а не двумя независимыми реализациями.
"""

from sqlalchemy.orm import Session

from app.scheduling.models.schedule_draft import ScheduleDraft
from app.scheduling.services import presentation
from app.scheduling.services.plan_next_group import MAX_ELIGIBLE
from app.scheduling.services.split_data import (
    SplitSnapshot,
    intersect_free_for,
    split_snapshot,
)
from app.scheduling.services.split_plan import LIMIT_FEW
from app.scheduling.services.window_catalog import QUANTUM_MIN, build_catalog
from app.scheduling.services.window_lessons import next_group_name

# Подпись горизонта: она объясняет, какие недели проверены.
HORIZON_LABEL = presentation.HORIZON_LABEL

# Состояния секции: взаимоисключающие значения `windows_state`.
STATE_HINT = "hint"
STATE_EMPTY_DRAFT = "empty-draft"
STATE_BELOW_MIN = "below-min"
STATE_BAD_WORKDAY = "bad-workday"
STATE_NO_INTERVALS = "no-intervals"
STATE_TOO_MANY = "too-many"
STATE_SINGLE = "single"
STATE_SINGLE_PARTIAL = "single-partial"
STATE_SPLIT = "split"
STATE_SPLIT_PARTIAL = "split-partial"
STATE_SPLIT_LIMITED = "split-limited"
STATE_SPLIT_TERMINAL = "split-terminal"

# Совместимость прежних имён (TOCRM-82): пустой результат с интервалами.
STATE_EMPTY = STATE_EMPTY_DRAFT

# Прежние константы оставлены как алиасы подписей: их импортируют
# существующие тесты и сервисы.
INITIAL_HINT = presentation.INITIAL_HINT
NO_INTERVALS = presentation.NO_INTERVALS_MESSAGE
NO_WINDOWS = presentation.NO_WINDOWS_MESSAGE
shortfall_label = presentation.shortfall_label


def _names(snapshot: SplitSnapshot, student_ids) -> list[str]:
    """Имена учеников в переданном порядке."""
    return [
        snapshot.member_names.get(student_id, student_id)
        for student_id in student_ids
    ]


def _panel_index(snapshot: SplitSnapshot) -> dict[str, int]:
    return {
        student_id: index
        for index, student_id in enumerate(snapshot.member_names)
    }


def _excluded_rows(snapshot: SplitSnapshot, plan) -> list[dict]:
    """Строки «Не вошли»: стадийные причины + `no-common-time` движка."""
    reasons: dict[str, str] = {}
    for exclusion in plan.merged_excluded(snapshot.excluded):
        reasons.setdefault(exclusion.student_id, exclusion.reason)
    order = _panel_index(snapshot)
    return [
        {
            "student_id": student_id,
            "name": snapshot.member_names.get(student_id, student_id),
            "reason": reasons[student_id],
            "reason_label": presentation.exclusion_reason_label(
                reasons[student_id]
            ),
        }
        for student_id in sorted(reasons, key=lambda value: order.get(value, 0))
    ]


def _stage_excluded_rows(snapshot: SplitSnapshot) -> list[dict]:
    """Только первые пять причин: для одиночного частичного плана."""
    order = _panel_index(snapshot)
    return [
        {
            "student_id": exclusion.student_id,
            "name": snapshot.member_names.get(
                exclusion.student_id, exclusion.student_id
            ),
            "reason": exclusion.reason,
            "reason_label": presentation.exclusion_reason_label(
                exclusion.reason
            ),
        }
        for exclusion in sorted(
            snapshot.excluded, key=lambda item: order.get(item.student_id, 0)
        )
    ]


def _shortfall(slots, draft: ScheduleDraft) -> str | None:
    if len(slots) < draft.lessons_per_week:
        return presentation.shortfall_label(
            len(slots), draft.lessons_per_week
        )
    return None


def _catalog_rows(rows, draft: ScheduleDraft) -> list[dict]:
    """Строки каталога для шаблона: подписи, границы ползунка и зоны.

    Вёрстка не считает проценты и не форматирует время сама: подписи, длина
    полоски занятия и доли красной зоны приходят готовыми (правило «шаблон
    не форматирует бизнес-данные»). Дорожка ползунка покрывает всё окно, а
    полоска занятия — его долю `duration / окно`, поэтому занятие читается
    как отрезок окна, а не точка. Красные зоны считаются от окна: это его
    первые и последние 15 минут.
    """
    duration = draft.duration_min
    prepared: list[dict] = []
    for row in rows:
        span = row.last_start_min - row.first_start_min
        window_len = row.window_end_min - row.window_start_min
        # Дорожка — всё окно; сам ползунок (и его бегунок-полоска) занимают
        # диапазон `[первая позиция, последняя + длительность]`: при таком
        # совпадении бегунка с диапазоном нативный range ставит полоску ровно
        # во время занятия, без пересчётов в JS. Поэтому ширина полоски —
        # длительность в долях диапазона ползунка, а не окна.
        input_lead = row.first_start_min - row.window_start_min
        input_len = row.last_start_min + duration - row.first_start_min
        prepared.append(
            {
                "weekday": row.weekday,
                "date": row.date,
                "value": f"{row.weekday}:{row.first_start_min}",
                "weekday_label": presentation.weekday_label(row.weekday),
                "label": presentation.catalog_slot_label(
                    row.weekday, row.first_start_min, duration
                ),
                "window_note": presentation.catalog_window_note(row, duration),
                "neighbor_note": presentation.neighbor_note(row),
                "window_start": row.window_start_min,
                "window_end": row.window_end_min,
                "first": row.first_start_min,
                "last": row.last_start_min,
                "duration": duration,
                "has_range": span > 0,
                "bar_pct": round(duration * 100 / input_len, 2),
                "input_lead_pct": round(input_lead * 100 / window_len, 2),
                "input_span_pct": round(input_len * 100 / window_len, 2),
                "red_lead": row.red_lead_min,
                "red_tail": row.red_tail_min,
                "red_lead_pct": (
                    round(row.red_lead_min * 100 / window_len, 2)
                    if window_len > 0
                    else 0
                ),
                "red_tail_pct": (
                    round(row.red_tail_min * 100 / window_len, 2)
                    if window_len > 0
                    else 0
                ),
            }
        )
    return prepared


def _catalog(snapshot: SplitSnapshot, member_ids, draft: ScheduleDraft):
    """Строки каталога окон для состава `member_ids`.

    Каталог строится по пересечению свободных окон состава — тому же, что
    у движка подбора, — и по занятости репетитора. Правило «окно →
    допустимые позиции» одно на рендер и POST (TOCRM-79).
    """
    free = intersect_free_for(snapshot.free_by_member_by_date, member_ids)
    rows = build_catalog(free, snapshot.busy_by_date, draft.duration_min)
    return _catalog_rows(rows, draft)


def _catalog_context(
    rows, draft: ScheduleDraft, *, prefix: str = "windows"
) -> dict:
    """Контекст каталога: строки, лимит флагов и признак неполного набора.

    `*_catalog_incomplete` — окон меньше, чем занятий в неделю: такой набор
    не набрать ни при каком числе флагов, и кнопка создания остаётся
    недоступной (решение D10 design'а). Префикс разделяет каталог
    подгруппы и каталог одиночного плана в состоянии `split-partial`.
    """
    limit = draft.lessons_per_week
    incomplete = len(rows) < limit
    return {
        f"{prefix}_catalog": list(rows),
        f"{prefix}_catalog_limit": limit,
        f"{prefix}_catalog_incomplete": incomplete,
        f"{prefix}_catalog_shortfall": _shortfall(rows, draft),
        f"{prefix}_catalog_duration": draft.duration_min,
        f"{prefix}_catalog_step": QUANTUM_MIN,
        f"{prefix}_catalog_enabled": bool(rows) and not incomplete,
        f"{prefix}_catalog_has_neighbor": any(
            row["neighbor_note"] for row in rows
        ),
    }


def _coverage(snapshot: SplitSnapshot, member_ids) -> str | None:
    if len(member_ids) == snapshot.total_members:
        return None
    return presentation.coverage_label(
        len(member_ids), snapshot.total_members
    )


def _group_context(
    db: Session,
    snapshot: SplitSnapshot,
    plan,
    draft: ScheduleDraft,
    *,
    with_name: bool,
    with_remaining: bool,
    with_excluded: bool,
) -> dict:
    """Общий контекст карточки «Предлагаемая группа» и предпросмотров.

    Слоты движка здесь не показываются: тело карточки — каталог окон
    подгруппы (TOCRM-79). Полнота недели считается по числу строк
    каталога, а не по набору движка: человек выбирает любые N окон.
    """
    rows = _catalog(snapshot, plan.member_ids, draft)
    incomplete = len(rows) < draft.lessons_per_week
    return {
        "windows_group_member_ids": list(plan.member_ids),
        "windows_group_members": _names(snapshot, plan.member_ids),
        "windows_group_shortfall": _shortfall(rows, draft),
        "windows_group_coverage": _coverage(snapshot, plan.member_ids),
        "windows_group_name": (
            next_group_name(db, draft) if with_name else None
        ),
        "windows_group_can_create": bool(
            with_name and plan.member_ids and not incomplete
        ),
        "windows_group_excluded": (
            _excluded_rows(snapshot, plan) if with_excluded else []
        ),
        "windows_group_remaining": (
            _names(snapshot, plan.remaining) if with_remaining else []
        ),
        "windows_group_remaining_label": (
            presentation.remaining_label(len(plan.remaining))
            if with_remaining and plan.remaining
            else None
        ),
        **_catalog_context(rows, draft),
    }


def _base_context(
    draft: ScheduleDraft, *, split_error: str = ""
) -> dict:
    return {
        "draft": draft,
        "windows_split_error": (
            presentation.SPLIT_ERROR_MESSAGE if split_error else ""
        ),
    }


def windows_context(
    db: Session,
    draft: ScheduleDraft,
    *,
    run: bool = False,
    split_error: str = "",
    done: bool = False,
) -> dict:
    """Контекст секции окон; движок вызывается только при `run=True`.

    `split_error` — фиксированный текст «состав изменился» после
    неудачной сверки слотов; произвольный query в разметку не попадает.
    `done` учитывается только при пустом составе: ссылка «Подобрать окна»
    его не повторяет, поэтому сообщение показывается один раз.
    """
    context = _base_context(draft, split_error=split_error)
    if not run:
        context.update(
            {
                "windows_state": STATE_HINT,
                "windows_hint": presentation.INITIAL_HINT,
            }
        )
        return context

    snapshot = split_snapshot(db, draft)
    total = snapshot.total_members
    minimum = draft.min_members

    if total == 0:
        context.update(
            {
                "windows_state": STATE_EMPTY_DRAFT,
                "windows_empty": (
                    presentation.DONE_MESSAGE
                    if done
                    else presentation.EMPTY_DRAFT_MESSAGE
                ),
                "windows_can_create": False,
            }
        )
        return context

    if total < minimum:
        context.update(
            {
                "windows_state": STATE_BELOW_MIN,
                "windows_empty": presentation.below_min_message(minimum),
                "windows_can_create": False,
            }
        )
        return context

    if snapshot.workday_broken:
        context.update(
            {
                "windows_state": STATE_BAD_WORKDAY,
                "windows_empty": presentation.BAD_WORKDAY_MESSAGE,
                "windows_can_create": False,
            }
        )
        return context

    if not snapshot.has_any_intervals:
        context.update(
            {
                "windows_state": STATE_NO_INTERVALS,
                "windows_empty": presentation.NO_INTERVALS_MESSAGE,
                "windows_can_create": False,
            }
        )
        return context

    eligible = snapshot.eligible_ids
    plan = snapshot.plan

    if not eligible:
        context.update(
            {
                "windows_state": STATE_SPLIT_TERMINAL,
                "windows_message": presentation.terminal_empty_message(total),
                "windows_group_excluded": _excluded_rows(snapshot, plan),
                "windows_can_create": False,
            }
        )
        return context

    if len(eligible) < minimum:
        context.update(
            {
                "windows_state": STATE_SPLIT_LIMITED,
                "windows_limit_reason": LIMIT_FEW,
                "windows_limit_message": presentation.limit_message(
                    LIMIT_FEW, len(eligible), minimum
                ),
                "windows_terminal_hint": presentation.TERMINAL_HINT,
                "windows_can_create": False,
                **_group_context(
                    db,
                    snapshot,
                    plan,
                    draft,
                    with_name=False,
                    with_remaining=False,
                    with_excluded=False,
                ),
            }
        )
        return context

    if len(eligible) > MAX_ELIGIBLE:
        context.update(
            {
                "windows_state": STATE_TOO_MANY,
                "windows_message": presentation.too_many_message(len(eligible)),
                "windows_too_many_members": _names(snapshot, eligible),
                "windows_can_create": False,
            }
        )
        return context

    single_rows = _catalog(snapshot, list(snapshot.member_names), draft)
    single_full = len(single_rows) >= draft.lessons_per_week
    single_partial = bool(single_rows) and not single_full

    # Полный одиночный план при составе ≤ max важнее разбиения.
    if total <= draft.max_members and single_full:
        context.update(
            {
                "windows_state": STATE_SINGLE,
                "windows_horizon": HORIZON_LABEL,
                "windows_can_create": True,
                **_catalog_context(single_rows, draft),
            }
        )
        return context

    group_rows = _catalog(snapshot, plan.member_ids, draft)
    group_full = len(group_rows) >= draft.lessons_per_week

    if group_full and plan.member_ids and not plan.limit_reason:
        context.update(
            {
                "windows_state": STATE_SPLIT,
                "windows_horizon": HORIZON_LABEL,
                "windows_can_create": False,
                **_group_context(
                    db,
                    snapshot,
                    plan,
                    draft,
                    with_name=True,
                    with_remaining=True,
                    with_excluded=True,
                ),
            }
        )
        return context

    if plan.limit_reason:
        context.update(
            {
                "windows_state": STATE_SPLIT_LIMITED,
                "windows_limit_reason": plan.limit_reason,
                "windows_limit_message": presentation.limit_message(
                    plan.limit_reason, len(plan.member_ids), minimum
                ),
                "windows_terminal_hint": presentation.TERMINAL_HINT,
                "windows_horizon": (
                    HORIZON_LABEL
                    if plan.limit_reason != LIMIT_FEW
                    else None
                ),
                "windows_can_create": False,
                **_group_context(
                    db,
                    snapshot,
                    plan,
                    draft,
                    with_name=False,
                    with_remaining=False,
                    with_excluded=plan.limit_reason == "tiny",
                ),
            }
        )
        return context

    if plan.terminal or not plan.member_ids:
        context.update(
            {
                "windows_state": STATE_SPLIT_TERMINAL,
                "windows_message": presentation.TERMINAL_NO_SLOTS_MESSAGE,
                "windows_group_excluded": _excluded_rows(snapshot, plan),
                "windows_can_create": False,
            }
        )
        return context

    # Частичный план: лучшая подгруппа равна всему составу или меньше него.
    # Окон меньше недельного набора, поэтому кнопки создания нет (D10).
    if (
        total <= draft.max_members
        and len(plan.member_ids) == total
        and plan.member_ids
    ):
        context.update(
            {
                "windows_state": STATE_SINGLE_PARTIAL,
                "windows_horizon": HORIZON_LABEL,
                "windows_can_create": False,
                "windows_single_excluded": _stage_excluded_rows(snapshot),
                **_catalog_context(single_rows, draft),
            }
        )
        return context

    context.update(
        {
            "windows_state": STATE_SPLIT_PARTIAL,
            "windows_can_create": False,
            **_group_context(
                db,
                snapshot,
                plan,
                draft,
                with_name=False,
                with_remaining=False,
                with_excluded=False,
            ),
        }
    )
    if total > draft.max_members:
        context["windows_split_partial_hint"] = (
            "В черновике больше учеников, чем максимум группы "
            f"({draft.max_members}). Уменьшите состав или ослабьте "
            "интервалы, чтобы собрать полную неделю."
        )
    elif single_partial:
        # Частичный одиночный план по всему составу допустим: показываем
        # его каталог под предпросмотром подгруппы, а список «Не вошли» —
        # под ним. Кнопка недоступна: окон меньше, чем занятий в неделю.
        context.update(
            {
                "windows_single_excluded": _stage_excluded_rows(snapshot),
                **_catalog_context(single_rows, draft, prefix="windows_single"),
            }
        )
    return context
