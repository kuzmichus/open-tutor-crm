"""Тесты моделей черновика расписания: дефолты, CHECK-ограничения, каскады.

CHECK-ограничения SQLite срабатывают на INSERT, поэтому недопустимые
строки кладутся `add()` без flush: упасть обязан `commit()` фикстуры
`expect_integrity_error`, а не вспомогательный flush внутри блока.
"""

from datetime import UTC, datetime

import pytest

from app.database import SessionLocal
from app.scheduling.models.schedule_draft import ScheduleDraft
from app.scheduling.models.schedule_draft_interval import ScheduleDraftInterval
from app.scheduling.models.schedule_draft_member import ScheduleDraftMember


def _draft(db, tutor_id: str, flush: bool = True, **extra) -> ScheduleDraft:
    """Черновик с валидными значениями по умолчанию (параметры можно сменить).

    `flush=False` — для тестов CHECK-ограничений: недопустимая строка
    должна упасть на `commit()` фикстуры `expect_integrity_error`,
    а не на вспомогательном flush внутри блока.
    """
    values = {
        "name": "Черновик ОГЭ",
        "min_members": 2,
        "max_members": 4,
        "duration_min": 60,
        "lessons_per_week": 2,
    }
    values.update(extra)
    draft = ScheduleDraft(tutor_id=tutor_id, **values)
    db.add(draft)
    if flush:
        db.flush()
    return draft


def _member(db, draft: ScheduleDraft, student_id: str) -> ScheduleDraftMember:
    """Участник черновика (интервалы привязаны к нему, не к черновику)."""
    member = ScheduleDraftMember(draft_id=draft.id, student_id=student_id)
    db.add(member)
    db.flush()
    return member


def test_draft_object_defaults():
    """Создание объекта: таблица называется по-своему, поля не подставляются."""
    draft = ScheduleDraft(
        tutor_id="tutor-1",
        name="Черновик",
        min_members=2,
        max_members=4,
        duration_min=60,
        lessons_per_week=2,
    )
    assert draft.__tablename__ == "schedule_drafts"


def test_draft_saved_with_uuid_and_timestamps(tutor_factory):
    """При сохранении черновик получает uuid4-id и обе метки времени."""
    tutor_id = tutor_factory()

    with SessionLocal() as db:
        draft = _draft(db, tutor_id)
        db.commit()
        draft_id = draft.id

    assert len(draft_id) == 36
    with SessionLocal() as db:
        saved = db.get(ScheduleDraft, draft_id)
        assert saved.created_at is not None
        assert saved.updated_at is not None


def test_draft_member_created_at_defaults_to_now(tutor_factory, student_factory):
    """Дата добавления участника — момент вставки («сейчас»)."""
    tutor_id = tutor_factory()
    student_id = student_factory(tutor_id=tutor_id)
    # SQLite возвращает naive datetime (без зоны) — сравниваем без зоны.
    before = datetime.now(UTC).replace(tzinfo=None)

    with SessionLocal() as db:
        draft = _draft(db, tutor_id)
        member = ScheduleDraftMember(draft_id=draft.id, student_id=student_id)
        db.add(member)
        db.commit()
        member_id = member.id

    with SessionLocal() as db:
        saved = db.get(ScheduleDraftMember, member_id)
        assert saved.created_at is not None
        assert saved.created_at >= before


def test_draft_interval_created_at_defaults_to_now(tutor_factory, student_factory):
    """Дата создания интервала — момент вставки («сейчас»)."""
    tutor_id = tutor_factory()
    student_id = student_factory(tutor_id=tutor_id)

    with SessionLocal() as db:
        draft = _draft(db, tutor_id)
        member = _member(db, draft, student_id)
        interval = ScheduleDraftInterval(
            member_id=member.id, weekday=2, start_min=960, end_min=1080
        )
        db.add(interval)
        db.commit()
        interval_id = interval.id

    with SessionLocal() as db:
        saved = db.get(ScheduleDraftInterval, interval_id)
        assert saved.created_at is not None


def test_interval_saved_with_member_id(tutor_factory, student_factory):
    """Интервал сохраняется с обязательным `member_id` участника."""
    tutor_id = tutor_factory()
    student_id = student_factory(tutor_id=tutor_id)

    with SessionLocal() as db:
        draft = _draft(db, tutor_id)
        member = _member(db, draft, student_id)
        interval = ScheduleDraftInterval(
            member_id=member.id, weekday=1, start_min=600, end_min=700
        )
        db.add(interval)
        db.commit()
        interval_id = interval.id

    with SessionLocal() as db:
        saved = db.get(ScheduleDraftInterval, interval_id)
        assert saved.member_id == member.id


def test_interval_requires_member_id(expect_integrity_error, tutor_factory):
    """`member_id` NOT NULL: интервал без участника отклоняется."""
    tutor_id = tutor_factory()
    with expect_integrity_error() as db:
        draft = _draft(db, tutor_id)
        db.add(
            ScheduleDraftInterval(
                member_id="", weekday=0, start_min=960, end_min=1080
            )
        )


def test_interval_valid_values_are_saved(tutor_factory, student_factory):
    """Граничные корректные значения (воскресенье, 0:00–23:59) сохраняются."""
    tutor_id = tutor_factory()
    student_id = student_factory(tutor_id=tutor_id)

    with SessionLocal() as db:
        draft = _draft(db, tutor_id)
        member = _member(db, draft, student_id)
        db.add(
            ScheduleDraftInterval(
                member_id=member.id, weekday=6, start_min=0, end_min=1439
            )
        )
        db.commit()

    with SessionLocal() as db:
        assert db.query(ScheduleDraftInterval).count() == 1


# --------------------------------------------------------------------------
# CHECK-ограничения: недопустимое значение не сохраняется даже в обход формы
# --------------------------------------------------------------------------


def test_draft_duration_out_of_closed_list_rejected(expect_integrity_error, tutor_factory):
    """Длительность вне закрытого списка `LESSON_DURATIONS` отклоняет БД."""
    tutor_id = tutor_factory()
    with expect_integrity_error() as db:
        db.add(
            ScheduleDraft(
                tutor_id=tutor_id,
                name="Плохая длительность",
                min_members=2,
                max_members=4,
                duration_min=61,
                lessons_per_week=2,
            )
        )


def test_draft_members_bounds_rejected(expect_integrity_error, tutor_factory):
    """Состав вне диапазона 1–10 отклоняется обоими CHECK'ами.

    Коммит внутри блока не делаем: упасть обязан коммит фикстуры.
    """
    tutor_id = tutor_factory()
    with expect_integrity_error() as db:
        _draft(db, tutor_id, flush=False, min_members=0, max_members=4)
    with expect_integrity_error() as db:
        _draft(db, tutor_id, flush=False, min_members=2, max_members=11)


def test_draft_min_above_max_rejected(expect_integrity_error, tutor_factory):
    """Минимальный состав больше максимального отклоняет CHECK порядка."""
    tutor_id = tutor_factory()
    with expect_integrity_error() as db:
        _draft(db, tutor_id, flush=False, min_members=5, max_members=2)


def test_draft_lessons_per_week_bounds_rejected(expect_integrity_error, tutor_factory):
    """Занятий в неделю меньше 1 или больше 7 отклоняет CHECK."""
    tutor_id = tutor_factory()
    with expect_integrity_error() as db:
        _draft(db, tutor_id, flush=False, lessons_per_week=0)
    with expect_integrity_error() as db:
        _draft(db, tutor_id, flush=False, lessons_per_week=8)


def test_interval_weekday_out_of_range_rejected(expect_integrity_error, tutor_factory, student_factory):
    """День недели вне 0–6 отклоняется CHECK'ом."""
    tutor_id = tutor_factory()
    student_id = student_factory(tutor_id=tutor_id)
    with expect_integrity_error() as db:
        draft = _draft(db, tutor_id)
        member = _member(db, draft, student_id)
        db.add(
            ScheduleDraftInterval(
                member_id=member.id, weekday=7, start_min=960, end_min=1080
            )
        )


def test_interval_end_not_after_start_rejected(expect_integrity_error, tutor_factory, student_factory):
    """Конец не позже начала (включая равенство) отклоняется CHECK'ом."""
    tutor_id = tutor_factory()
    student_id = student_factory(tutor_id=tutor_id)
    with expect_integrity_error() as db:
        draft = _draft(db, tutor_id)
        member = _member(db, draft, student_id)
        db.add(
            ScheduleDraftInterval(
                member_id=member.id, weekday=0, start_min=1080, end_min=960
            )
        )
    with expect_integrity_error() as db:
        draft = _draft(db, tutor_id)
        member = _member(db, draft, student_id)
        db.add(
            ScheduleDraftInterval(
                member_id=member.id, weekday=0, start_min=1080, end_min=1080
            )
        )


def test_interval_minutes_out_of_range_rejected(expect_integrity_error, tutor_factory, student_factory):
    """Минуты вне диапазона 0–1439 отклоняются CHECK'ами границ."""
    tutor_id = tutor_factory()
    student_id = student_factory(tutor_id=tutor_id)
    with expect_integrity_error() as db:
        draft = _draft(db, tutor_id)
        member = _member(db, draft, student_id)
        db.add(
            ScheduleDraftInterval(
                member_id=member.id, weekday=0, start_min=-10, end_min=600
            )
        )
    with expect_integrity_error() as db:
        draft = _draft(db, tutor_id)
        member = _member(db, draft, student_id)
        db.add(
            ScheduleDraftInterval(
                member_id=member.id, weekday=0, start_min=600, end_min=1440
            )
        )


def test_member_duplicate_pair_rejected(expect_integrity_error, tutor_factory, student_factory):
    """Повторное добавление ученика в один черновик ловит UNIQUE пары."""
    tutor_id = tutor_factory()
    student_id = student_factory(tutor_id=tutor_id)
    with expect_integrity_error() as db:
        draft = _draft(db, tutor_id)
        db.add(ScheduleDraftMember(draft_id=draft.id, student_id=student_id))
        db.commit()
        db.add(ScheduleDraftMember(draft_id=draft.id, student_id=student_id))


def test_student_can_be_in_two_drafts(tutor_factory, student_factory):
    """Один ученик может состоять в разных черновиках (UNIQUE только на пару)."""
    tutor_id = tutor_factory()
    student_id = student_factory(tutor_id=tutor_id)

    with SessionLocal() as db:
        first = _draft(db, tutor_id, name="Вариант А")
        second = _draft(db, tutor_id, name="Вариант Б")
        db.add(ScheduleDraftMember(draft_id=first.id, student_id=student_id))
        db.add(ScheduleDraftMember(draft_id=second.id, student_id=student_id))
        db.commit()

    with SessionLocal() as db:
        rows = db.query(ScheduleDraftMember).all()
        assert {row.draft_id for row in rows} == {first.id, second.id}


# --------------------------------------------------------------------------
# Каскады
# --------------------------------------------------------------------------


def test_deleting_draft_cascades_members_and_intervals(tutor_factory, student_factory):
    """Удаление черновика уносит состав и интервалы; ученики остаются."""
    tutor_id = tutor_factory()
    student_id = student_factory(tutor_id=tutor_id)

    with SessionLocal() as db:
        draft = _draft(db, tutor_id)
        member = _member(db, draft, student_id)
        db.add(
            ScheduleDraftInterval(
                member_id=member.id, weekday=1, start_min=960, end_min=1080
            )
        )
        db.commit()
        draft_id = draft.id

    with SessionLocal() as db:
        db.delete(db.get(ScheduleDraft, draft_id))
        db.commit()
        assert db.query(ScheduleDraftMember).count() == 0
        assert db.query(ScheduleDraftInterval).count() == 0

    # Ученик не удаляется вместе с черновиком.
    from app.student.models.student import Student

    with SessionLocal() as db:
        assert db.get(Student, student_id) is not None


def test_deleting_member_cascades_his_intervals(tutor_factory, student_factory):
    """Удаление участника уносит только его интервалы, соседние остаются."""
    tutor_id = tutor_factory()
    first_student = student_factory(tutor_id=tutor_id)
    second_student = student_factory(tutor_id=tutor_id)

    with SessionLocal() as db:
        draft = _draft(db, tutor_id)
        first = _member(db, draft, first_student)
        second = _member(db, draft, second_student)
        db.add(
            ScheduleDraftInterval(
                member_id=first.id, weekday=1, start_min=600, end_min=700
            )
        )
        db.add(
            ScheduleDraftInterval(
                member_id=second.id, weekday=2, start_min=800, end_min=900
            )
        )
        db.commit()
        first_id, second_id = first.id, second.id

    with SessionLocal() as db:
        db.delete(db.get(ScheduleDraftMember, first_id))
        db.commit()
        assert db.query(ScheduleDraftMember).count() == 1
        remaining = db.query(ScheduleDraftInterval).one()
        assert remaining.member_id == second_id


def test_deleting_student_cascades_intervals_in_all_drafts(tutor_factory, student_factory):
    """Удаление записи ученика уносит его членства и интервалы во всех черновиках."""
    tutor_id = tutor_factory()
    student_id = student_factory(tutor_id=tutor_id)
    other_student = student_factory(tutor_id=tutor_id)

    with SessionLocal() as db:
        first = _draft(db, tutor_id, name="Вариант А")
        second = _draft(db, tutor_id, name="Вариант Б")
        own_first = _member(db, first, student_id)
        own_second = _member(db, second, student_id)
        _member(db, first, other_student)
        db.add(
            ScheduleDraftInterval(
                member_id=own_first.id, weekday=0, start_min=600, end_min=700
            )
        )
        db.add(
            ScheduleDraftInterval(
                member_id=own_second.id, weekday=1, start_min=700, end_min=800
            )
        )
        db.commit()
        draft_ids = (first.id, second.id)

    from app.student.models.student import Student

    with SessionLocal() as db:
        db.delete(db.get(Student, student_id))
        db.commit()
        # Членства удалённого ученика ушли, остальные и черновики целы.
        assert db.query(ScheduleDraftMember).count() == 1
        assert db.query(ScheduleDraftInterval).count() == 0
        for draft_id in draft_ids:
            assert db.get(ScheduleDraft, draft_id) is not None


def test_deleting_tutor_cascades_drafts(tutor_factory, student_factory):
    """Удаление репетитора уносит его черновики и их строки."""
    from app.tutor.models.tutor import Tutor

    tutor_id = tutor_factory()
    student_id = student_factory(tutor_id=tutor_id)

    with SessionLocal() as db:
        draft = _draft(db, tutor_id)
        db.add(ScheduleDraftMember(draft_id=draft.id, student_id=student_id))
        db.commit()
        draft_id = draft.id

    with SessionLocal() as db:
        db.delete(db.get(Tutor, tutor_id))
        db.commit()
        assert db.get(ScheduleDraft, draft_id) is None
        assert db.query(ScheduleDraftMember).count() == 0


def test_deleting_student_cascades_membership(tutor_factory, student_factory):
    """Удаление ученика уходит из черновика, сам черновик остаётся."""
    tutor_id = tutor_factory()
    student_id = student_factory(tutor_id=tutor_id)

    with SessionLocal() as db:
        draft = _draft(db, tutor_id)
        member = _member(db, draft, student_id)
        db.add(
            ScheduleDraftInterval(
                member_id=member.id, weekday=1, start_min=600, end_min=700
            )
        )
        db.commit()
        draft_id = draft.id

    from app.student.models.student import Student

    with SessionLocal() as db:
        db.delete(db.get(Student, student_id))
        db.commit()
        assert db.query(ScheduleDraftMember).count() == 0
        assert db.get(ScheduleDraft, draft_id) is not None
