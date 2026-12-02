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
from app.scheduling.services import availability
from app.scheduling.services.availability import (
    clip_to_workday,
    horizon_days,
    local_minute_span,
    merge_intervals,
    subtract_intervals,
)
from app.scheduling.services.plan_windows import plan_windows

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
    duration_min: int = 60,
    lessons_per_week: int = 1,
    name: str = "Черновик ОГЭ",
    min_members: int = 1,
    max_members: int = 4,
) -> str:
    """Черновик с интервалами для интеграционных тестов."""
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
        for weekday, start_min, end_min in intervals:
            db.add(
                ScheduleDraftInterval(
                    draft_id=draft.id,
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
    """Движок не смотрит на min/max состава: учеников может быть ноль."""
    tutor_id = tutor_factory()
    draft_id = _create_draft(tutor_id, min_members=2, max_members=4)

    result = _plan(draft_id)

    assert len(result) == 1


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
