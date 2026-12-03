"""Тесты движка подбора окон (TOCRM-81).

Первая часть — unit-тесты чистой функции `plan_windows` и чистой
интервальной арифметики: без БД и фикстур. Вторая — интеграционные
сценарии публичного `availability.plan_windows(db, draft)`: занятость
уроками и недоступности действительно уменьшают окна, а движок ничего
не пишет.
"""

from dataclasses import FrozenInstanceError
from datetime import UTC, date, datetime, timedelta

import pytest

from app.database import SessionLocal
from app.scheduling.models.schedule_draft import ScheduleDraft
from app.scheduling.models.schedule_draft_interval import ScheduleDraftInterval
from app.scheduling.models.schedule_draft_member import ScheduleDraftMember
from app.scheduling.services import availability
from app.scheduling.services.availability import (
    clip_to_workday,
    horizon_days,
    intersect_intervals,
    local_minute_span,
    merge_intervals,
    subtract_intervals,
    week_template_by_member,
)
from app.scheduling.services.plan_windows import plan_windows
from app.student.models.student import Student

MONDAY = date(2026, 10, 12)
TODAY_MONDAY = date(2026, 10, 5)


def _horizon(start: date = MONDAY, days: int = 28) -> list[date]:
    """Даты горизонта от `start` (по умолчанию — понедельник)."""
    return [start + timedelta(days=offset) for offset in range(days)]


def _free(
    by_weekday: dict[int, list[tuple[int, int]]],
    start: date = MONDAY,
    days: int = 28,
) -> dict[date, list[tuple[int, int]]]:
    """Свободные окна всех дат горизонта по шаблону дней недели."""
    result: dict[date, list[tuple[int, int]]] = {}
    for day in _horizon(start, days):
        windows = by_weekday.get(day.weekday())
        if windows is not None:
            result[day] = list(windows)
    return result


# --------------------------------------------------------------------------
# Чистый подбор: пустота, объём, сетка
# --------------------------------------------------------------------------


def test_no_free_dates_gives_empty_result():
    """Нет дат — нет и кандидатов."""
    assert plan_windows({}, 60, 2) == []


def test_window_shorter_than_lesson_is_not_candidate():
    """Окно короче занятия начала не даёт, но остаётся в ширине дня."""
    free = _free({0: [(600, 630)]})

    assert plan_windows(free, 60, 1) == []


def test_partial_set_when_fewer_days_than_needed():
    """Кандидатов меньше N — возвращается частичный набор без ошибки."""
    free = _free(
        {
            0: [(600, 660)],
            2: [(600, 660)],
            4: [(600, 660)],
        }
    )

    result = plan_windows(free, 60, 5)

    assert [window.weekday for window in result] == [0, 2, 4]


def test_single_lesson_returns_earliest_fitting_time():
    """N=1 — самый широкий день и самое раннее допустимое время."""
    free = _free(
        {
            0: [(600, 660)],
            1: [(600, 1080)],
        }
    )

    result = plan_windows(free, 60, 1)

    assert len(result) == 1
    assert result[0].weekday == 1
    assert result[0].start_min == 600
    assert result[0].end_min == 660


def test_seven_lessons_return_every_weekday():
    """N=7 и семь кандидатов — в наборе все дни недели."""
    free = _free({weekday: [(600, 660)] for weekday in range(7)})

    result = plan_windows(free, 60, 7)

    assert sorted(window.weekday for window in result) == list(range(7))


def test_quantum_rounds_start_up_to_global_grid():
    """Окно с 16:10 даёт первый кандидат 16:15, а не 16:10."""
    free = _free({0: [(970, 1080)]})

    result = plan_windows(free, 60, 1)

    assert result[0].start_min == 975


def test_slot_can_touch_window_end_exactly():
    """Слот, заканчивающийся ровно на границе окна, допустим."""
    free = _free({0: [(600, 660)]})

    result = plan_windows(free, 60, 1)

    assert result[0].start_min == 600
    assert result[0].end_min == 660


def test_time_is_valid_when_it_fits_at_least_one_date():
    """Время остаётся кандидатом, даже если помещается лишь на одной дате."""
    start = MONDAY
    free = {
        start: [(600, 660)],
        start + timedelta(days=7): [(600, 630)],
        start + timedelta(days=14): [(600, 630)],
        start + timedelta(days=21): [(600, 630)],
    }

    result = plan_windows(free, 60, 1)

    assert result[0].start_min == 600


def test_width_sums_free_minutes_over_all_dates_of_weekday():
    """Ширина дня — сумма свободных минут по всем датам горизонта."""
    free = _free({0: [(600, 1080)]})

    result = plan_windows(free, 60, 1)

    assert result[0].width_min == 4 * 480


def test_overlapping_template_does_not_double_width():
    """Пересекающиеся интервалы одного дня не задваивают ширину."""
    free = _free({0: [(600, 720), (660, 780)]})

    result = plan_windows(free, 60, 1)

    # Объединение 600–780 = 180 минут × 4 даты.
    assert result[0].width_min == 4 * 180


def test_fragmented_windows_are_not_glued_across_busy():
    """Занятость делит окно: кандидат не может пересечь занятый отрезок."""
    free = _free({0: [(600, 720), (720, 840)]})
    # Окна соприкасаются, поэтому объединятся в одно 600–840.
    result = plan_windows(free, 60, 1)
    assert result[0].start_min == 600

    free = _free({0: [(600, 690), (750, 840)]})
    result = plan_windows(free, 120, 1)
    # 120 минут не помещаются ни в 90-минутное, ни в 90-минутное окно.
    assert result == []


def test_frozen_result_and_end_min():
    """Слот неизменяем, `end_min` равен началу плюс длительность."""
    free = _free({0: [(600, 660)]})

    window = plan_windows(free, 45, 1)[0]

    assert window.end_min == window.start_min + 45
    with pytest.raises(FrozenInstanceError):
        window.start_min = 0


def test_result_is_independent_of_input_order():
    """Порядок дат во входной карте не влияет на результат."""
    first = _free({0: [(600, 660)], 1: [(600, 1080)]})
    second = dict(reversed(list(first.items())))

    assert plan_windows(first, 60, 1) == plan_windows(second, 60, 1)


# --------------------------------------------------------------------------
# Чистый подбор: критерии ранжирования
# --------------------------------------------------------------------------


def test_width_is_primary_criterion():
    """Большая суммарная ширина набора выигрывает."""
    free = _free(
        {
            0: [(600, 660)],
            1: [(600, 720)],
            2: [(600, 780)],
        }
    )

    result = plan_windows(free, 60, 2)

    assert [window.weekday for window in result] == [1, 2]


def test_uniformity_beats_lower_weekday_tie_break():
    """При равной ширине и времени побеждает равномерный набор.

    Полный перебор даёт Пн+Чт; жадный выбор «Пн, затем следующий по
    порядку Вт» дал бы соседние дни.
    """
    free = _free({weekday: [(600, 660)] for weekday in range(7)})

    result = plan_windows(free, 60, 2)

    assert [window.weekday for window in result] == [0, 3]


def test_friday_monday_gap_is_circular():
    """Неделя замкнута: разрыв Пт→Пн считается равным 3 дням."""
    # Пт(4) + Пн(0) → расстояния (3, 4); Пт(4) + Сб(5) → (1, 6).
    free = _free({4: [(600, 660)], 5: [(600, 660)]})
    free.update(_free({0: [(600, 660)]}))

    result = plan_windows(free, 60, 2)

    assert [window.weekday for window in result] == [0, 4]


def test_earlier_time_wins_when_width_is_equal():
    """При равной ширине побеждает более раннее время начала."""
    free = _free(
        {
            0: [(720, 780)],
            1: [(600, 660)],
        }
    )

    result = plan_windows(free, 60, 1)

    assert result[0].weekday == 1
    assert result[0].start_min == 600


def test_lower_weekday_wins_on_full_tie():
    """При полном равенстве побеждает меньший день недели."""
    free = _free(
        {
            2: [(600, 660)],
            5: [(600, 660)],
        }
    )

    result = plan_windows(free, 60, 1)

    assert result[0].weekday == 2


def test_result_is_ordered_by_weekday():
    """Выдача упорядочена по дню недели независимо от порядка выбора."""
    free = _free(
        {
            0: [(600, 660)],
            1: [(600, 660)],
            2: [(600, 660)],
        }
    )

    result = plan_windows(free, 60, 3)

    assert [window.weekday for window in result] == [0, 1, 2]


# --------------------------------------------------------------------------
# Чистая интервальная арифметика
# --------------------------------------------------------------------------


def test_merge_intervals_merges_overlaps_and_touches():
    """Пересечения и касания объединяются, пустые отрезки отбрасываются."""
    assert merge_intervals([(600, 700), (650, 720), (720, 780)]) == [(600, 780)]
    assert merge_intervals([(600, 600), (700, 650)]) == []


def test_subtract_intervals_keeps_touching_windows():
    """Касание границ занятостью не является."""
    assert subtract_intervals([(600, 780)], [(780, 840)]) == [(600, 780)]
    assert subtract_intervals([(600, 780)], [(540, 600)]) == [(600, 780)]


def test_subtract_intervals_splits_window():
    """Занятость в середине окна делит его на два."""
    assert subtract_intervals([(600, 840)], [(660, 720)]) == [
        (600, 660),
        (720, 840),
    ]


def test_clip_to_workday_and_broken_bounds():
    """Обрезка рабочим днём; битые границы дают пустой результат."""
    assert clip_to_workday([(480, 1200)], 600, 1080) == [(600, 1080)]
    assert clip_to_workday([(480, 540)], 600, 1080) == []
    assert clip_to_workday([(480, 1200)], 1080, 600) == []
    assert clip_to_workday([(480, 1200)], 600, 600) == []


def test_intersect_intervals_keeps_only_common_part():
    """Пересечение двух списков оставляет общие отрезки и не даёт нулевых."""
    assert intersect_intervals([(600, 720)], [(660, 840)]) == [(660, 720)]
    assert intersect_intervals([(600, 700)], [(700, 800)]) == []
    assert intersect_intervals([(600, 700), (800, 900)], [(650, 850)]) == [
        (650, 700),
        (800, 850),
    ]


class _Interval:
    """Минимальный интервал для чистых функций шаблона недели."""

    def __init__(self, weekday: int, start_min: int, end_min: int):
        self.weekday = weekday
        self.start_min = start_min
        self.end_min = end_min


def test_week_template_unions_intervals_inside_member():
    """Интервалы одного участника объединяются, включая касание границ."""
    template = week_template_by_member(
        {"a": [_Interval(0, 600, 700), _Interval(0, 700, 800)]}
    )

    assert template == {0: [(600, 800)]}


def test_week_template_intersects_members():
    """Общий шаблон — пересечение объединений всех участников."""
    template = week_template_by_member(
        {
            "a": [_Interval(0, 600, 720)],
            "b": [_Interval(0, 660, 840)],
        }
    )

    assert template == {0: [(660, 720)]}


def test_week_template_three_members_strict_intersection():
    """Пересечение строго всех участников, а не попарное."""
    template = week_template_by_member(
        {
            "a": [_Interval(0, 600, 900)],
            "b": [_Interval(0, 700, 1000)],
            "c": [_Interval(0, 800, 1100)],
        }
    )

    assert template == {0: [(800, 900)]}


def test_week_template_member_without_day_drops_day():
    """Участник без интервалов дня обнуляет этот день."""
    template = week_template_by_member(
        {
            "a": [_Interval(0, 600, 700), _Interval(1, 600, 700)],
            "b": [_Interval(0, 650, 750)],
        }
    )

    assert template == {0: [(650, 700)]}


def test_week_template_member_without_intervals_drops_everything():
    """Участник без интервалов вообще обнуляет весь шаблон."""
    template = week_template_by_member(
        {"a": [_Interval(0, 600, 700)], "b": []}
    )

    assert template == {}


def test_week_template_without_members_is_empty():
    """Черновик без участников даёт пустой шаблон."""
    assert week_template_by_member({}) == {}


def test_local_minute_span_clamps_neighbours():
    """Урок накануне оставляет утру только перешедшую часть."""
    tutor = _Tutor("UTC")
    lesson_start = datetime(2026, 10, 11, 23, 30, tzinfo=UTC)

    assert local_minute_span(lesson_start, 60, MONDAY, tutor) == (0, 30)
    assert local_minute_span(lesson_start, 60, MONDAY - timedelta(days=1), tutor) == (
        1410,
        1440,
    )
    assert local_minute_span(lesson_start, 60, MONDAY + timedelta(days=1), tutor) == (
        0,
        0,
    )


def test_horizon_starts_next_monday_even_on_monday():
    """Горизонт — 28 дат со строго следующего понедельника."""
    days = horizon_days(TODAY_MONDAY)

    assert len(days) == 28
    assert days[0] == MONDAY
    assert days[-1] == MONDAY + timedelta(days=27)


class _Tutor:
    """Минимальный репетитор для чистых функций: только зона."""

    def __init__(self, timezone: str):
        self.timezone = timezone


# --------------------------------------------------------------------------
# Интеграционные сценарии (Session, ScheduleDraft)
# --------------------------------------------------------------------------


def _create_draft(
    tutor_id: str,
    *,
    intervals: tuple[tuple[int, int, int], ...] = ((0, 600, 1080),),
    member_intervals: tuple[tuple[tuple[int, int, int], ...], ...] | None = None,
    duration_min: int = 60,
    lessons_per_week: int = 1,
    name: str = "Черновик ОГЭ",
    min_members: int = 1,
    max_members: int = 4,
) -> str:
    """Черновик с участниками и их интервалами для интеграционных тестов.

    `intervals` — интервалы единственного участника; `member_intervals`
    задаёт интервалы каждого участника отдельно (приоритетнее) и создаёт
    столько участников, сколько групп передано.
    """
    groups = member_intervals if member_intervals is not None else (intervals,)
    with SessionLocal() as db:
        draft = ScheduleDraft(
            tutor_id=tutor_id,
            name=name,
            min_members=min_members,
            max_members=max_members,
            duration_min=duration_min,
            lessons_per_week=lessons_per_week,
        )
        db.add(draft)
        db.flush()
        for index, group in enumerate(groups):
            student = Student(tutor_id=tutor_id, first_name=f"Участник {index}")
            db.add(student)
            db.flush()
            member = ScheduleDraftMember(
                draft_id=draft.id, student_id=student.id
            )
            db.add(member)
            db.flush()
            for weekday, start_min, end_min in group:
                db.add(
                    ScheduleDraftInterval(
                        member_id=member.id,
                        weekday=weekday,
                        start_min=start_min,
                        end_min=end_min,
                    )
                )
        db.commit()
        return draft.id


def _plan(draft_id: str):
    """Публичный адаптер по id черновика в свежей сессии."""
    with SessionLocal() as db:
        draft = db.get(ScheduleDraft, draft_id)
        return availability.plan_windows(db, draft)


@pytest.fixture()
def monday_today(monkeypatch):
    """Фиксирует «сегодня» понедельником: горизонт стартует через неделю."""
    monkeypatch.setattr(
        "app.scheduling.services.availability.today_local",
        lambda tutor: TODAY_MONDAY,
    )


def test_lesson_reduces_window_width(tutor_factory, student_factory, lesson_factory, monday_today):
    """Урок в понедельник уменьшает ширину и не сдвигает раннее время."""
    tutor_id = tutor_factory()
    draft_id = _create_draft(tutor_id)
    lesson_factory(
        student_id=student_factory(tutor_id=tutor_id),
        starts_at=datetime(2026, 10, 12, 12, 0, tzinfo=UTC),
        duration_min=60,
    )

    result = _plan(draft_id)

    assert len(result) == 1
    assert result[0].weekday == 0
    assert result[0].start_min == 600
    assert result[0].width_min == 4 * 480 - 60


def test_group_lesson_reduces_window_too(tutor_factory, group_factory, lesson_factory, monday_today):
    """Занятость группового урока тоже вычитается."""
    tutor_id = tutor_factory()
    draft_id = _create_draft(tutor_id)
    lesson_factory(
        group_id=group_factory(tutor_id=tutor_id),
        starts_at=datetime(2026, 10, 12, 10, 0, tzinfo=UTC),
        duration_min=60,
    )

    result = _plan(draft_id)

    assert result[0].width_min == 4 * 480 - 60


@pytest.mark.parametrize("status", ["cancelled", "rescheduled"])
def test_not_held_lessons_do_not_reduce_window(
    status, tutor_factory, student_factory, lesson_factory, monday_today
):
    """Отменённый и перенесённый уроки время не занимают."""
    tutor_id = tutor_factory()
    draft_id = _create_draft(tutor_id)
    lesson_factory(
        student_id=student_factory(tutor_id=tutor_id),
        starts_at=datetime(2026, 10, 12, 12, 0, tzinfo=UTC),
        duration_min=60,
        status=status,
    )

    result = _plan(draft_id)

    assert result[0].width_min == 4 * 480


def test_other_tutor_lesson_does_not_reduce_window(
    tutor_factory, student_factory, lesson_factory, monday_today
):
    """Урок чужого репетитора в окна не попадает."""
    tutor_id = tutor_factory()
    draft_id = _create_draft(tutor_id)
    other_tutor = tutor_factory()
    lesson_factory(
        student_id=student_factory(tutor_id=other_tutor),
        starts_at=datetime(2026, 10, 12, 12, 0, tzinfo=UTC),
        duration_min=60,
    )

    result = _plan(draft_id)

    assert result[0].width_min == 4 * 480


def test_vacation_excludes_single_date(tutor_factory, unavailability_factory, monday_today):
    """Отпуск исключает дату целиком, остальные даты дня недели остаются."""
    tutor_id = tutor_factory()
    draft_id = _create_draft(tutor_id)
    unavailability_factory(
        tutor_id=tutor_id,
        mode="period",
        reason="vacation",
        start_date=MONDAY,
        end_date=MONDAY,
    )

    result = _plan(draft_id)

    assert result[0].weekday == 0
    assert result[0].width_min == 3 * 480


def test_weekday_dayoff_removes_all_dates(tutor_factory, unavailability_factory, monday_today):
    """Постоянный выходной в понедельник убирает понедельник из кандидатов."""
    tutor_id = tutor_factory()
    draft_id = _create_draft(tutor_id, intervals=((0, 600, 1080), (1, 600, 1080)))
    unavailability_factory(
        tutor_id=tutor_id,
        mode="weekday",
        reason="dayoff",
        weekday=0,
    )

    result = _plan(draft_id)

    assert [window.weekday for window in result] == [1]


def test_duration_snapshot_ignores_profile_change(tutor_factory, monday_today):
    """Длительность берётся из черновика, а не из текущей настройки."""
    from app.tutor.services.settings import save_settings

    tutor_id = tutor_factory()
    draft_id = _create_draft(tutor_id, duration_min=60)
    save_settings(
        SessionLocal(),
        tutor_id,
        {"default_lesson_duration": 90},
    )

    result = _plan(draft_id)

    assert result[0].end_min - result[0].start_min == 60


def test_works_without_saved_settings(tutor_factory, monday_today):
    """Без строки настроек работают дефолты профиля."""
    tutor_id = tutor_factory()
    draft_id = _create_draft(tutor_id)

    result = _plan(draft_id)

    assert len(result) == 1


def test_member_bounds_do_not_filter_windows(tutor_factory, monday_today):
    """Движок не смотрит на min/max состава: границы не отсекают участников."""
    tutor_id = tutor_factory()
    draft_id = _create_draft(tutor_id, min_members=2, max_members=4)

    result = _plan(draft_id)

    assert len(result) == 1


def test_draft_without_members_gives_empty_result(tutor_factory, monday_today):
    """Черновик без участников — пустой результат без падения."""
    tutor_id = tutor_factory()
    draft_id = _create_draft(tutor_id, member_intervals=())

    assert _plan(draft_id) == []


def test_member_without_intervals_gives_empty_result(
    tutor_factory, monday_today
):
    """Участник без интервалов молча обнуляет подбор."""
    tutor_id = tutor_factory()
    draft_id = _create_draft(
        tutor_id,
        member_intervals=(((0, 600, 1080),), ()),
    )

    assert _plan(draft_id) == []


def test_member_without_weekday_interval_gives_empty_result(
    tutor_factory, monday_today
):
    """Участник без интервалов конкретного дня обнуляет этот день."""
    tutor_id = tutor_factory()
    draft_id = _create_draft(
        tutor_id,
        member_intervals=(
            ((0, 600, 1080),),
            ((1, 600, 1080),),
        ),
    )

    assert _plan(draft_id) == []


def test_union_inside_member_expands_day(tutor_factory, monday_today):
    """Интервалы одного участника объединяются в его доступность дня."""
    tutor_id = tutor_factory()
    draft_id = _create_draft(
        tutor_id,
        intervals=((0, 600, 700), (0, 700, 1080)),
    )

    result = _plan(draft_id)

    assert len(result) == 1
    assert result[0].width_min == 4 * 480


def test_intersection_of_two_members(tutor_factory, monday_today):
    """Общий шаблон — пересечение доступности двух участников."""
    tutor_id = tutor_factory()
    draft_id = _create_draft(
        tutor_id,
        member_intervals=(
            ((0, 600, 720),),
            ((0, 660, 840),),
        ),
    )

    result = _plan(draft_id)

    assert len(result) == 1
    assert result[0].weekday == 0
    assert result[0].start_min == 660
    assert result[0].width_min == 4 * 60


def test_intersection_of_three_members(tutor_factory, monday_today):
    """Пересечение строго всех участников: третий сужает общий шаблон."""
    tutor_id = tutor_factory()
    draft_id = _create_draft(
        tutor_id,
        member_intervals=(
            ((0, 600, 900),),
            ((0, 700, 1000),),
            ((0, 800, 1100),),
        ),
    )

    result = _plan(draft_id)

    # Сетка 15 минут: 13:20 поднимается до 13:30, ширина дня 100 минут.
    assert result[0].start_min == 810
    assert result[0].width_min == 4 * 100


def test_intersection_uses_all_members_regardless_of_min_members(
    tutor_factory, monday_today
):
    """Пересечение по всем участникам, даже если min_members меньше состава."""
    tutor_id = tutor_factory()
    draft_id = _create_draft(
        tutor_id,
        member_intervals=(
            ((0, 600, 900),),
            ((0, 800, 1000),),
        ),
        min_members=1,
    )

    result = _plan(draft_id)

    # Сетка 15 минут: 13:20 поднимается до 13:30, ширина дня 100 минут.
    assert result[0].start_min == 810
    assert result[0].width_min == 4 * 100


def test_non_intersecting_members_give_empty_result(tutor_factory, monday_today):
    """Нет общей минуты — нет и кандидатов."""
    tutor_id = tutor_factory()
    draft_id = _create_draft(
        tutor_id,
        member_intervals=(
            ((0, 600, 700),),
            ((0, 800, 900),),
        ),
    )

    assert _plan(draft_id) == []


def test_member_touching_boundaries_gives_empty_result(
    tutor_factory, monday_today
):
    """Касание границ пересечением не считается."""
    tutor_id = tutor_factory()
    draft_id = _create_draft(
        tutor_id,
        member_intervals=(
            ((0, 600, 700),),
            ((0, 700, 800),),
        ),
    )

    assert _plan(draft_id) == []


def test_intersection_keeps_several_separate_windows(tutor_factory, monday_today):
    """Общее пересечение может дать несколько раздельных окон одного дня."""
    tutor_id = tutor_factory()
    draft_id = _create_draft(
        tutor_id,
        member_intervals=(
            ((0, 600, 720), (0, 800, 920)),
            ((0, 650, 920),),
        ),
        lessons_per_week=1,
    )

    result = _plan(draft_id)

    # Пересечение: 650–720 и 800–920; ширина дня (70 + 120) × 4 даты.
    assert len(result) == 1
    assert result[0].start_min == 660
    assert result[0].width_min == 4 * 190


def test_intersection_is_independent_of_member_order(tutor_factory, monday_today):
    """Порядок участников не влияет на результат пересечения."""
    tutor_id = tutor_factory()
    first = _create_draft(
        tutor_id,
        name="Порядок А",
        member_intervals=(
            ((0, 600, 900),),
            ((0, 800, 1000),),
        ),
    )
    second = _create_draft(
        tutor_id,
        name="Порядок Б",
        member_intervals=(
            ((0, 800, 1000),),
            ((0, 600, 900),),
        ),
    )

    assert _plan(first) == _plan(second)


def test_intersection_does_not_double_width(tutor_factory, monday_today):
    """Пересечение не задваивает ширину: общий отрезок считается один раз."""
    tutor_id = tutor_factory()
    draft_id = _create_draft(
        tutor_id,
        member_intervals=(
            ((0, 600, 900), (0, 700, 1000)),
            ((0, 600, 900),),
        ),
    )

    result = _plan(draft_id)

    # У первого участника объединение 600–1000, пересечение — 600–900.
    assert result[0].width_min == 4 * 300


def _count_queries(action) -> int:
    """Считает SQL-запросы, выполненные `action`."""
    from sqlalchemy import event

    from app.database import engine

    counter = {"count": 0}

    def _on_execute(*args, **kwargs):
        counter["count"] += 1

    event.listen(engine, "before_cursor_execute", _on_execute)
    try:
        action()
    finally:
        event.remove(engine, "before_cursor_execute", _on_execute)
    return counter["count"]


def test_interval_query_count_does_not_grow_with_members(
    tutor_factory, monday_today
):
    """Пакетная выборка интервалов по участникам не даёт N+1."""
    tutor_id = tutor_factory()
    one = _create_draft(tutor_id, name="Один участник")
    many = _create_draft(
        tutor_id,
        name="Много участников",
        member_intervals=tuple(
            ((0, 600, 1080),) for _ in range(8)
        ),
    )

    with SessionLocal() as db:
        one_count = _count_queries(
            lambda: availability.plan_windows(db, db.get(ScheduleDraft, one))
        )
    with SessionLocal() as db:
        many_count = _count_queries(
            lambda: availability.plan_windows(db, db.get(ScheduleDraft, many))
        )

    assert many_count == one_count, (
        f"запросов на восемь участников {many_count}, на одного {one_count}: "
        "появился N+1"
    )


def test_slots_do_not_reduce_window(tutor_factory, slot_factory, monday_today):
    """Окна для записи и брони в v1 занятостью не считаются."""
    tutor_id = tutor_factory()
    draft_id = _create_draft(tutor_id)
    slot_factory(
        tutor_id=tutor_id,
        starts_at=datetime(2026, 10, 12, 10, 0, tzinfo=UTC),
        duration_min=60,
    )

    result = _plan(draft_id)

    assert result[0].width_min == 4 * 480


def test_engine_does_not_write_to_db(tutor_factory, monday_today):
    """Подбор не меняет строки черновика и его `updated_at`."""
    tutor_id = tutor_factory()
    draft_id = _create_draft(tutor_id)

    with SessionLocal() as db:
        before = db.get(ScheduleDraft, draft_id)
        before_updated = before.updated_at
        before_rows = db.query(ScheduleDraft).count()

    _plan(draft_id)

    with SessionLocal() as db:
        after = db.get(ScheduleDraft, draft_id)
        assert after.updated_at == before_updated
        assert db.query(ScheduleDraft).count() == before_rows
