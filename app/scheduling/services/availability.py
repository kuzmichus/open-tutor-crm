"""Свободные окна горизонта и публичная точка входа движка подбора.

Адаптер между БД и чистым алгоритмом (`plan_windows.plan_windows`):
читает черновик, настройки рабочего дня, уроки репетитора и отметки
недоступности, собирает свободные окна 28 локальных дат и отдаёт их
алгоритму. Ничего не пишет: только SELECT, обёрнутые в `no_autoflush`,
чтобы чтение не запускало autoflush транзакции вызывающей стороны.

Занятость — только репетитора и только уроки: окна для записи, брони и
уроки участников в других группах в v1 не учитываются (решение эпика
TOCRM-79). Отметка недоступности не имеет времени начала/конца, поэтому
исключает дату целиком.

Интервалы уроков переводятся в локальные минуты суток и прижимаются к
`[0, 1440)`: занятие, начавшееся накануне и перешедшее через полночь,
вычитает утренние минуты следующего дня, а не теряется.

Доступность участника — объединение его интервалов дня недели; общий
шаблон дня — пересечение объединений всех участников черновика
(строго всех; подбор по подмножествам состава вне объёма). Участник
без интервалов обнуляет результат без различения причин — причина
видна на карточке черновика у его строки.
"""

from datetime import date, datetime, timedelta

from sqlalchemy.orm import Session

from app.calendar.services.presentation import clock_to_minutes
from app.common.services.tutor_time import (
    local_day_bounds,
    to_local,
    today_local,
)
from app.lesson.models.lesson import Lesson
from app.scheduling.models.schedule_draft import ScheduleDraft
from app.scheduling.services.drafts import list_intervals_by_member
from app.scheduling.services.plan_windows import (
    MINUTES_PER_DAY,
    merge_intervals,
    plan_windows as plan_from_free,
)
from app.scheduling.services.planned_window import PlannedWindow
from app.slot.services.busy import lessons_for_range
from app.tutor.models.tutor import Tutor
from app.tutor.services.settings import get_settings
from app.unavailability.services.marks import coverage_for_week

# Горизонт: 4 недели со строго следующего понедельника.
HORIZON_WEEKS = 4
HORIZON_DAYS = HORIZON_WEEKS * 7


def subtract_intervals(
    free: list[tuple[int, int]], busy: list[tuple[int, int]]
) -> list[tuple[int, int]]:
    """Вычитает занятость из свободных отрезков (полуинтервалы).

    Касание границ конфликтом не является: окно 14:00–14:40 и урок
    14:40–15:20 дают оба окна, как `busy.overlaps`.
    """
    result = merge_intervals(free)
    for busy_start, busy_end in merge_intervals(busy):
        next_result: list[tuple[int, int]] = []
        for start, end in result:
            if busy_end <= start or busy_start >= end:
                next_result.append((start, end))
                continue
            if start < busy_start:
                next_result.append((start, busy_start))
            if busy_end < end:
                next_result.append((busy_end, end))
        result = next_result
    return result


def clip_to_workday(
    intervals: list[tuple[int, int]], workday_start: int, workday_end: int
) -> list[tuple[int, int]]:
    """Пересечение шаблона дня с рабочим днём; битые границы — пусто.

    `workday_start >= workday_end` — ноль минут, как `workday_minutes`:
    страница не должна падать на испорченной настройке профиля.
    """
    if workday_end <= workday_start:
        return []
    clipped: list[tuple[int, int]] = []
    for start, end in intervals:
        left = max(start, workday_start)
        right = min(end, workday_end)
        if left < right:
            clipped.append((left, right))
    return merge_intervals(clipped)


def local_minute_span(
    starts_at: datetime, duration_min: int, day: date, tutor: Tutor
) -> tuple[int, int]:
    """Отрезок урока в минутах суток `day`, прижатый к `[0, 1440)`.

    Урок соседних суток даёт отрезок за границей суток и после прижимания
    либо исчезает, либо оставляет только «перешедшую» часть — как
    `stats/services/heatmap.py::_day_minutes`.
    """
    local = to_local(starts_at, tutor)
    start = (local.date() - day).days * MINUTES_PER_DAY
    start += local.hour * 60 + local.minute
    end = start + duration_min
    s = max(0, start)
    end = max(s, min(MINUTES_PER_DAY, end))
    return s, end


def busy_by_date(
    lessons: list[Lesson],
    days: list[date],
    tutor: Tutor,
) -> dict[date, list[tuple[int, int]]]:
    """Занятость уроков по датам горизонта в локальных минутах суток.

    Один проход по уже загруженным урокам: SQL-выборка одна на горизонт,
    разложение по датам — в Python (без N+1).
    """
    busy: dict[date, list[tuple[int, int]]] = {}
    for lesson in lessons:
        duration = lesson.duration_min or 0
        for day in days:
            start, end = local_minute_span(lesson.starts_at, duration, day, tutor)
            if start < end:
                busy.setdefault(day, []).append((start, end))
    return busy


def horizon_days(today: date) -> list[date]:
    """28 дат горизонта со строго следующего понедельника.

    Если сегодня понедельник, старт — через 7 дней: «следующая неделя»
    не включает текущую, даже её последние дни.
    """
    start = today + timedelta(days=7 - today.weekday())
    return [start + timedelta(days=offset) for offset in range(HORIZON_DAYS)]


def intersect_intervals(
    first: list[tuple[int, int]], second: list[tuple[int, int]]
) -> list[tuple[int, int]]:
    """Пересечение двух списков полуинтервалов (оба уже отсортированы).

    Двухуказательный проход: касание границ не даёт отрезка, отрезок
    нулевой длины отбрасывается.
    """
    result: list[tuple[int, int]] = []
    i, j = 0, 0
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


def week_template_by_member(
    intervals_by_member: dict[str, list],
) -> dict[int, list[tuple[int, int]]]:
    """Общий шаблон недели: объединение интервалов каждого участника,
    затем пересечение объединений всех участников.

    Участник без интервалов (или без интервалов конкретного дня)
    обнуляет этот день: доступность черновика — строго пересечение
    всех участников. Черновик без участников даёт пустой шаблон.
    """
    if not intervals_by_member:
        return {}

    # Объединение внутри участника: его пересекающиеся и касающиеся
    # собственные окна склеиваются в один отрезок.
    member_days: dict[str, dict[int, list[tuple[int, int]]]] = {}
    for member_id, intervals in intervals_by_member.items():
        day_intervals: dict[int, list[tuple[int, int]]] = {}
        for interval in intervals:
            day_intervals.setdefault(interval.weekday, []).append(
                (interval.start_min, interval.end_min)
            )
        member_days[member_id] = {
            weekday: merge_intervals(spans)
            for weekday, spans in day_intervals.items()
        }

    # Пересечение объединений: день остаётся кандидатом, только если у
    # каждого участника есть интервалы этого дня недели.
    template: dict[int, list[tuple[int, int]]] = {}
    for weekday in range(7):
        per_member = [
            days[weekday] for days in member_days.values() if weekday in days
        ]
        if len(per_member) != len(member_days):
            continue
        common = per_member[0]
        for spans in per_member[1:]:
            common = intersect_intervals(common, spans)
            if not common:
                break
        if common:
            template[weekday] = common
    return template


def free_by_date(
    days: list[date],
    template: dict[int, list[tuple[int, int]]],
    workday_start: int,
    workday_end: int,
    busy: dict[date, list[tuple[int, int]]],
    unavailable: set[date],
) -> dict[date, list[tuple[int, int]]]:
    """Свободные окна каждой даты горизонта.

    Дата недоступности в результат не попадает вовсе: у отметки нет
    времени, она закрывает весь день. Дата без интервалов шаблона тоже
    не попадает — «полного рабочего дня» по умолчанию нет.
    """
    result: dict[date, list[tuple[int, int]]] = {}
    for day in days:
        if day in unavailable:
            continue
        day_intervals = template.get(day.weekday())
        if not day_intervals:
            continue
        clipped = clip_to_workday(day_intervals, workday_start, workday_end)
        if not clipped:
            continue
        result[day] = subtract_intervals(clipped, merge_intervals(busy.get(day, [])))
    return result


def plan_windows(db: Session, draft: ScheduleDraft) -> list[PlannedWindow]:
    """Один лучший набор недельных слотов для сохранённого черновика.

    Публичная точка входа экрана TOCRM-82: принимает сессию и черновик,
    сама читает `Tutor` для зоны педагога. Не пишет в БД и не проверяет
    доступ — вызывающая сторона получает черновик через owned-access.
    """
    with db.no_autoflush:
        tutor = db.get(Tutor, draft.tutor_id)
        if tutor is None:
            return []
        settings = get_settings(db, draft.tutor_id)
        grouped = list_intervals_by_member(db, draft.id)
        template = week_template_by_member(grouped)
        days = horizon_days(today_local(tutor))

        # Границы горизонта — локальные сутки, переведённые в UTC по
        # отдельности: прибавление недель к UTC сдвигало бы дни.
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

    busy = busy_by_date(lessons, days, tutor)
    free = free_by_date(
        days,
        template,
        clock_to_minutes(settings.workday_start),
        clock_to_minutes(settings.workday_end),
        busy,
        unavailable,
    )
    return plan_from_free(free, draft.duration_min, draft.lessons_per_week)
