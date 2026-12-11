"""Снимок данных для авторазбиения черновика (TOCRM-84).

Один проход по БД собирает всё, что нужно экрану и POST создания:
состав в порядке панели, шаблоны доступности, свободные окна по датам,
причины исключения и план по всему составу. Дальше расчёт идёт в памяти
под `db.no_autoflush`; число SQL-запросов не растёт с числом подмножеств.
"""

from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy.orm import Session

from app.calendar.services.presentation import clock_to_minutes
from app.common.services.tutor_time import (
    local_day_bounds,
    today_local,
)
from app.group.services.members import student_full_name
from app.scheduling.models.schedule_draft import ScheduleDraft
from app.scheduling.services.availability import (
    HORIZON_WEEKS,
    busy_by_date,
    clip_to_workday,
    free_by_date,
    horizon_days,
)
from app.scheduling.services.drafts import (
    list_intervals_by_member,
    list_members,
)
from app.scheduling.services.plan_next_group import (
    MAX_ELIGIBLE,
    FreeByDate,
    TemplateByDay,
    plan_next_group,
)
from app.scheduling.services.plan_windows import (
    merge_intervals,
    plan_windows,
)
from app.scheduling.services.planned_window import PlannedWindow
from app.scheduling.services.split_exclusion import (
    ALL_DATES_UNAVAILABLE,
    ALL_WINDOWS_BUSY,
    NO_INTERVALS,
    NO_WORKDAY_WINDOW,
    WINDOW_TOO_SHORT,
    SplitExclusion,
)
from app.scheduling.services.split_params import SplitParams
from app.scheduling.services.split_plan import SplitPlan
from app.slot.services.busy import lessons_for_range
from app.tutor.models.tutor import Tutor
from app.tutor.services.settings import get_settings
from app.unavailability.services.marks import coverage_for_week


@dataclass(frozen=True)
class SplitSnapshot:
    """Всё, что нужно секции окон и проверке POST создания подгруппы."""

    member_names: dict[str, str]
    total_members: int
    has_any_intervals: bool
    workday_broken: bool
    eligible_ids: tuple[str, ...]
    excluded: tuple[SplitExclusion, ...]
    plan: SplitPlan
    single_slots: tuple[PlannedWindow, ...]
    templates_by_member: dict[str, TemplateByDay]
    free_by_member_by_date: dict[str, FreeByDate]
    # Занятость уроков репетитора по датам горизонта. Свободные окна её уже
    # не содержат, но каталог окон отличает касание урока от края рабочего
    # дня только по ней: красная зона ставится там, где окно примыкает
    # именно к занятию.
    busy_by_date: dict[date, list[tuple[int, int]]]


def intersect_free_for(
    free_by_member_by_date: dict[str, FreeByDate],
    student_ids: list[str] | tuple[str, ...],
) -> FreeByDate:
    """Пересечение свободных окон выбранных учеников по датам.

    Используется и одиночным планом, и POST создания подгруппы: план
    подгруппы пересчитывается тем же способом, что и на экране.
    """
    result: FreeByDate | None = None
    for student_id in student_ids:
        windows = free_by_member_by_date.get(student_id, {})
        if result is None:
            result = {day: tuple(spans) for day, spans in windows.items()}
            continue
        common: FreeByDate = {}
        for day in result.keys() & windows.keys():
            spans = _intersect_spans(result[day], windows[day])
            if spans:
                common[day] = tuple(spans)
        result = common
    return result or {}


def _intersect_spans(
    first: tuple[tuple[int, int], ...], second: tuple[tuple[int, int], ...]
) -> list[tuple[int, int]]:
    """Пересечение двух отсортированных наборов полуинтервалов."""
    result: list[tuple[int, int]] = []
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


def _member_template(
    intervals: list,
    workday_start: int,
    workday_end: int,
) -> TemplateByDay:
    """Объединённые интервалы участника по дням, обрезанные рабочим днём."""
    by_day: dict[int, list[tuple[int, int]]] = {}
    for interval in intervals:
        by_day.setdefault(interval.weekday, []).append(
            (interval.start_min, interval.end_min)
        )
    template: TemplateByDay = {}
    for weekday, spans in by_day.items():
        clipped = clip_to_workday(merge_intervals(spans), workday_start, workday_end)
        if clipped:
            template[weekday] = tuple(clipped)
    return template


def _fits_any_slot(
    free: FreeByDate, duration_min: int
) -> bool:
    """Есть ли хотя бы один слот нужной длительности после занятости."""
    return bool(plan_windows(free, duration_min, 1))


def split_snapshot(db: Session, draft: ScheduleDraft) -> SplitSnapshot:
    """Собирает снимок авторазбиения одним проходом по БД."""
    with db.no_autoflush:
        tutor = db.get(Tutor, draft.tutor_id)
        if tutor is None:
            return SplitSnapshot(
                member_names={},
                total_members=0,
                has_any_intervals=False,
                workday_broken=False,
                eligible_ids=(),
                excluded=(),
                plan=SplitPlan(terminal=True),
                single_slots=(),
                templates_by_member={},
                free_by_member_by_date={},
                busy_by_date={},
            )
        settings = get_settings(db, draft.tutor_id)
        rows = list_members(db, draft.id)
        grouped = list_intervals_by_member(db, draft.id)
        days = horizon_days(today_local(tutor))
        horizon_start, _ = local_day_bounds(days[0], tutor)
        _, horizon_end = local_day_bounds(days[-1], tutor)
        lessons = lessons_for_range(
            db, draft.tutor_id, horizon_start, horizon_end
        )
        unavailable: set[date] = set()
        for week in range(HORIZON_WEEKS):
            week_monday = days[0] + timedelta(days=week * 7)
            unavailable.update(
                coverage_for_week(db, draft.tutor_id, week_monday)
            )

    workday_start = clock_to_minutes(settings.workday_start)
    workday_end = clock_to_minutes(settings.workday_end)
    workday_broken = workday_end <= workday_start
    busy = busy_by_date(lessons, days, tutor)

    member_names: dict[str, str] = {}
    intervals_by_student: dict[str, list] = {}
    ordered_ids: list[str] = []
    for row in rows:
        student = row["student"]
        member = row["member"]
        member_names[student.id] = student_full_name(student)
        ordered_ids.append(student.id)
        intervals_by_student[student.id] = grouped.get(member.id, [])

    templates_by_member: dict[str, TemplateByDay] = {}
    free_by_member_by_date: dict[str, FreeByDate] = {}
    excluded: list[SplitExclusion] = []
    eligible_ids: list[str] = []
    has_any_intervals = False

    for student_id in ordered_ids:
        intervals = intervals_by_student[student_id]
        if intervals:
            has_any_intervals = True
        else:
            excluded.append(SplitExclusion(student_id, NO_INTERVALS))
            templates_by_member[student_id] = {}
            free_by_member_by_date[student_id] = {}
            continue

        template = _member_template(intervals, workday_start, workday_end)
        templates_by_member[student_id] = template
        if not template:
            excluded.append(SplitExclusion(student_id, NO_WORKDAY_WINDOW))
            free_by_member_by_date[student_id] = {}
            continue
        if not any(
            end - start >= draft.duration_min
            for spans in template.values()
            for start, end in spans
        ):
            excluded.append(SplitExclusion(student_id, WINDOW_TOO_SHORT))
            free_by_member_by_date[student_id] = {}
            continue

        template_dates = [
            day for day in days if day.weekday() in template
        ]
        if template_dates and all(day in unavailable for day in template_dates):
            excluded.append(SplitExclusion(student_id, ALL_DATES_UNAVAILABLE))
            free_by_member_by_date[student_id] = {}
            continue

        free = free_by_date(
            days,
            template,
            workday_start,
            workday_end,
            busy,
            unavailable,
        )
        free_by_member_by_date[student_id] = {
            day: tuple(spans) for day, spans in free.items()
        }
        if not _fits_any_slot(free_by_member_by_date[student_id], draft.duration_min):
            excluded.append(SplitExclusion(student_id, ALL_WINDOWS_BUSY))
            continue
        eligible_ids.append(student_id)

    params = SplitParams(
        min_members=draft.min_members,
        max_members=draft.max_members,
        lessons_per_week=draft.lessons_per_week,
        duration_min=draft.duration_min,
    )
    eligible_templates = {
        student_id: templates_by_member.get(student_id, {})
        for student_id in eligible_ids
    }
    eligible_free = {
        student_id: free_by_member_by_date.get(student_id, {})
        for student_id in eligible_ids
    }
    # Свыше порога итерация не запускается вовсе (спека: `too-many`):
    # перебирать подмножества 21+ учеников бессмысленно, экран всё равно
    # покажет сообщение о пределе.
    plan = (
        SplitPlan(terminal=True)
        if len(eligible_ids) > MAX_ELIGIBLE
        else plan_next_group(
            params, eligible_ids, eligible_templates, eligible_free
        )
    )

    single_free = intersect_free_for(free_by_member_by_date, ordered_ids)
    single_slots = tuple(
        plan_windows(single_free, draft.duration_min, draft.lessons_per_week)
    )

    return SplitSnapshot(
        member_names=member_names,
        total_members=len(ordered_ids),
        has_any_intervals=has_any_intervals,
        workday_broken=workday_broken,
        eligible_ids=tuple(eligible_ids),
        excluded=tuple(excluded),
        plan=plan,
        single_slots=single_slots,
        templates_by_member=templates_by_member,
        free_by_member_by_date=free_by_member_by_date,
        busy_by_date=busy,
    )
