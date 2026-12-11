"""Каталог окон волны черновика расписания (TOCRM-79).

Две части:

- unit-тесты чистого сервиса `window_catalog` и строки `WindowSlot`:
  сетка 5 минут, ближайшая дата дня недели, красные зоны, проверка
  набора слотов;
- интеграционный тест снимка: занятость уроков попадает в `SplitSnapshot`
  по тем же датам, что и свободные окна, иначе каталог не отличит касание
  урока от края рабочего дня.
"""

from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, time

import pytest

from app.database import SessionLocal
from app.common.services.tutor_time import today_local
from app.lesson.models.lesson import Lesson
from app.scheduling.models.schedule_draft import ScheduleDraft
from app.scheduling.models.schedule_draft_interval import ScheduleDraftInterval
from app.scheduling.models.schedule_draft_member import ScheduleDraftMember
from app.scheduling.services.availability import horizon_days
from app.scheduling.services.split_data import split_snapshot
from app.scheduling.services.window_catalog import (
    QUANTUM_MIN,
    allowed_starts,
    build_catalog,
    selection_allowed,
)
from app.scheduling.services.window_slot import WindowSlot
from app.student.models.student import Student
from app.tutor.models.tutor import Tutor
from app.tutor.services.settings import save_settings

PASSWORD = "Секретный-Пароль-1"

# Даты горизонта для чистых тестов: важны только дни недели.
MONDAY = datetime(2026, 10, 12).date()
WEDNESDAY = datetime(2026, 10, 14).date()


@pytest.fixture()
def owner(client, tutor_factory):
    """Репетитор, вошедший в клиент; возвращает его id."""
    tutor_id = tutor_factory(
        email="window-catalog@example.com", password=PASSWORD
    )
    client.post(
        "/tutor/login",
        data={"email": "window-catalog@example.com", "password": PASSWORD},
        follow_redirects=False,
    )
    return tutor_id


# --------------------------------------------------------------------------
# Строка каталога
# --------------------------------------------------------------------------


def test_window_slot_is_frozen():
    """Строка каталога неизменяема: рендер и POST используют одно правило."""
    row = WindowSlot(
        weekday=0,
        date=MONDAY,
        window_start_min=840,
        window_end_min=960,
        first_start_min=840,
        last_start_min=900,
        red_lead_min=0,
        red_tail_min=0,
        has_neighbor_before=False,
        has_neighbor_after=False,
    )

    with pytest.raises(FrozenInstanceError):
        row.first_start_min = 845  # type: ignore[misc]


def test_catalog_grid_step_is_five_minutes():
    """Позиции окна 14:00–16:00 при занятии 60 минут идут с шагом 5 минут."""
    rows = build_catalog({MONDAY: [(840, 960)]}, {}, 60)

    assert len(rows) == 1
    row = rows[0]
    assert (row.window_start_min, row.window_end_min) == (840, 960)
    assert (row.first_start_min, row.last_start_min) == (840, 900)
    assert QUANTUM_MIN == 5
    assert allowed_starts(rows, 0) == set(range(840, 901, 5))


def test_catalog_uses_global_grid_not_window_start():
    """Окно с 16:07 даёт позиции на сетке от полуночи: 16:10, 16:15."""
    rows = build_catalog({MONDAY: [(967, 1040)]}, {}, 60)

    assert rows[0].first_start_min == 970
    assert rows[0].last_start_min == 980


def test_window_shorter_than_lesson_is_skipped():
    """Окно короче занятия строки не даёт."""
    assert build_catalog({MONDAY: [(600, 630)]}, {}, 60) == []


def test_window_equal_to_lesson_has_single_position():
    """Окно 17:00–18:00 при занятии 60 минут: одна позиция, ползунка нет."""
    rows = build_catalog({MONDAY: [(1020, 1080)]}, {}, 60)

    assert len(rows) == 1
    assert rows[0].first_start_min == rows[0].last_start_min == 1020


def test_catalog_takes_nearest_date_with_fitting_window():
    """Окно дня недели берётся с первой даты, где оно помещается.

    Первая дата понедельника даёт окно короче занятия, вторая — подходящее:
    строка одна, и её дата — вторая.
    """
    second_monday = MONDAY.replace(day=19)
    rows = build_catalog(
        {
            MONDAY: [(600, 630)],
            second_monday: [(1080, 1140)],
        },
        {},
        60,
    )

    assert len(rows) == 1
    assert rows[0].date == second_monday
    assert rows[0].first_start_min == 1080


def test_catalog_has_one_row_per_window_not_per_date():
    """Одна дата дня недели даёт одну строку на окно, остальные не множат."""
    second_monday = MONDAY.replace(day=19)
    rows = build_catalog(
        {
            MONDAY: [(840, 960)],
            second_monday: [(840, 960)],
        },
        {},
        60,
    )

    assert len(rows) == 1
    assert rows[0].date == MONDAY


def test_catalog_keeps_two_windows_of_one_day():
    """Два окна понедельника — две строки, порядок по началу."""
    rows = build_catalog({MONDAY: [(900, 960), (720, 900)]}, {}, 60)

    assert [(row.window_start_min, row.window_end_min) for row in rows] == [
        (720, 900),
        (900, 960),
    ]


def test_catalog_sorted_by_weekday_and_start():
    """Строки идут в порядке `(weekday, start_min)`."""
    rows = build_catalog(
        {
            WEDNESDAY: [(1080, 1140)],
            MONDAY: [(1140, 1200), (1080, 1140)],
        },
        {},
        60,
    )

    assert [row.weekday for row in rows] == [0, 0, 2]
    assert [row.window_start_min for row in rows] == [1080, 1140, 1080]


# --------------------------------------------------------------------------
# Красные зоны
# --------------------------------------------------------------------------


def test_red_zone_before_lesson_touching_window_start():
    """Окно начинается сразу после урока — первые 15 минут красные."""
    rows = build_catalog({MONDAY: [(900, 1020)]}, {MONDAY: [(840, 900)]}, 60)

    assert rows[0].red_lead_min == 15
    assert rows[0].red_tail_min == 0
    assert rows[0].has_neighbor_before is True
    assert rows[0].has_neighbor_after is False


def test_red_zone_after_lesson_touching_window_end():
    """Окно заканчивается там, где начинается урок, — хвост красный."""
    rows = build_catalog({MONDAY: [(720, 840)]}, {MONDAY: [(840, 900)]}, 60)

    assert rows[0].red_lead_min == 0
    assert rows[0].red_tail_min == 15
    assert rows[0].has_neighbor_after is True


def test_workday_edges_have_no_red_zone():
    """Край рабочего дня без урока красной зоной не считается."""
    rows = build_catalog({MONDAY: [(600, 720)]}, {}, 60)

    assert rows[0].red_lead_min == 0
    assert rows[0].red_tail_min == 0


def test_red_zone_uses_row_date_only():
    """Занятость соседей берётся с даты строки, а не с других дат."""
    second_monday = MONDAY.replace(day=19)
    rows = build_catalog(
        {MONDAY: [(900, 1020)], second_monday: [(900, 1020)]},
        {MONDAY: [(840, 900)], second_monday: []},
        60,
    )

    assert len(rows) == 1
    assert rows[0].date == MONDAY
    assert rows[0].red_lead_min == 15


# --------------------------------------------------------------------------
# Проверка набора слотов
# --------------------------------------------------------------------------


def _rows():
    return build_catalog({MONDAY: [(840, 960)], WEDNESDAY: [(840, 960)]}, {}, 60)


def test_selection_allowed_for_valid_set():
    """Допустимый набор: по одному слоту на день в позициях окон."""
    assert selection_allowed(_rows(), [(0, 840), (2, 900)], 2) is True


def test_selection_rejects_wrong_count():
    """Число слотов не равно числу занятий в неделю."""
    assert selection_allowed(_rows(), [(0, 840)], 2) is False
    assert selection_allowed(_rows(), [(0, 840), (2, 840), (0, 900)], 3) is False


def test_selection_rejects_start_outside_positions():
    """Старт вне позиций окна (не на сетке или за пределами) недопустим."""
    assert selection_allowed(_rows(), [(0, 841), (2, 840)], 2) is False
    assert selection_allowed(_rows(), [(0, 905), (2, 840)], 2) is False


def test_selection_rejects_unknown_weekday():
    """День недели без строки каталога недопустим."""
    assert selection_allowed(_rows(), [(1, 840), (2, 840)], 2) is False


def test_selection_rejects_duplicate_weekday():
    """Два окна одного дня — не два занятия: дни не повторяются."""
    assert selection_allowed(_rows(), [(0, 840), (0, 900)], 2) is False


# --------------------------------------------------------------------------
# Снимок: занятость по датам
# --------------------------------------------------------------------------


def _draft(tutor_id, student_id, weekday, start_min, end_min):
    """Черновик с одним участником и одним интервалом напрямую в БД."""
    with SessionLocal() as db:
        draft = ScheduleDraft(
            tutor_id=tutor_id,
            name="Черновик каталога",
            min_members=1,
            max_members=4,
            duration_min=60,
            lessons_per_week=1,
        )
        db.add(draft)
        db.flush()
        member = ScheduleDraftMember(draft_id=draft.id, student_id=student_id)
        db.add(member)
        db.flush()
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


def test_snapshot_returns_busy_for_free_window_dates(owner, student_factory):
    """Снимок отдаёт занятость по тем же датам, что и свободные окна."""
    student_id = student_factory(tutor_id=owner)
    draft_id = _draft(owner, student_id, weekday=0, start_min=1080, end_min=1200)
    with SessionLocal() as db:
        tutor = db.get(Tutor, owner)
        monday = next(
            day for day in horizon_days(_today(tutor)) if day.weekday() == 0
        )
        db.add(
            Lesson(
                student_id=student_id,
                type="individual",
                starts_at=datetime.combine(monday, time(18, 0), tzinfo=UTC),
                duration_min=60,
                status="planned",
            )
        )
        db.commit()

        snapshot = split_snapshot(db, db.get(ScheduleDraft, draft_id))

    assert snapshot.busy_by_date[monday] == [(1080, 1140)]
    # Окно 18:00–20:00 после урока 18:00–19:00 — только 19:00–20:00.
    assert snapshot.free_by_member_by_date[student_id][monday] == ((1140, 1200),)


def test_snapshot_busy_is_empty_without_lessons(owner, student_factory):
    """Без уроков занятость пуста, каталог даёт строки только по окнам."""
    student_id = student_factory(tutor_id=owner)
    draft_id = _draft(owner, student_id, weekday=0, start_min=1080, end_min=1140)

    with SessionLocal() as db:
        snapshot = split_snapshot(db, db.get(ScheduleDraft, draft_id))

    assert snapshot.busy_by_date == {}
    rows = build_catalog(
        snapshot.free_by_member_by_date[student_id], snapshot.busy_by_date, 60
    )
    assert [row.weekday for row in rows] == [0]


def _today(tutor: Tutor):
    """Сегодняшняя локальная дата педагога (зона по умолчанию)."""
    return today_local(tutor)
