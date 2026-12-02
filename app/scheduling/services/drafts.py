"""Выборки черновиков расписания: список, карточка, состав и интервалы.

Связи объявлены только FK-колонками (без `relationship()`), поэтому
участники и интервалы подгружаются одним запросом с группировкой — без
N+1 на карточку (правило AGENTS.md п. 9).
"""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.scheduling.models.schedule_draft import ScheduleDraft
from app.scheduling.models.schedule_draft_interval import ScheduleDraftInterval
from app.scheduling.models.schedule_draft_member import ScheduleDraftMember
from app.student.models.student import Student


def list_drafts(db: Session, tutor_id: str) -> list[ScheduleDraft]:
    """Черновики репетитора: свежие сверху (по `updated_at`)."""
    stmt = (
        select(ScheduleDraft)
        .where(ScheduleDraft.tutor_id == tutor_id)
        .order_by(ScheduleDraft.updated_at.desc(), ScheduleDraft.id)
    )
    return list(db.scalars(stmt).all())


def member_counts(db: Session, draft_ids: list[str]) -> dict[str, int]:
    """Число учеников каждого черновика одним запросом (без N+1)."""
    if not draft_ids:
        return {}
    rows = db.execute(
        select(
            ScheduleDraftMember.draft_id,
            func.count().label("count"),
        )
        .where(ScheduleDraftMember.draft_id.in_(draft_ids))
        .group_by(ScheduleDraftMember.draft_id)
    ).all()
    return {draft_id: count for draft_id, count in rows}


def draft_options(db: Session, tutor_id: str) -> list[dict]:
    """Данные карточек списка: черновик и число его учеников."""
    drafts = list_drafts(db, tutor_id)
    counts = member_counts(db, [draft.id for draft in drafts])
    return [
        {"draft": draft, "member_count": counts.get(draft.id, 0)}
        for draft in drafts
    ]


def list_members(db: Session, draft_id: str) -> list[dict]:
    """Ученики черновика по времени добавления (одна выборка с JOIN)."""
    stmt = (
        select(ScheduleDraftMember, Student)
        .join(Student, Student.id == ScheduleDraftMember.student_id)
        .where(ScheduleDraftMember.draft_id == draft_id)
        .order_by(
            ScheduleDraftMember.created_at,
            Student.first_name,
            Student.last_name,
        )
    )
    return [
        {"member": member, "student": student}
        for member, student in db.execute(stmt)
    ]


def list_intervals(db: Session, draft_id: str) -> list[ScheduleDraftInterval]:
    """Интервалы черновика: по дню недели, затем по времени начала."""
    stmt = (
        select(ScheduleDraftInterval)
        .where(ScheduleDraftInterval.draft_id == draft_id)
        .order_by(
            ScheduleDraftInterval.weekday,
            ScheduleDraftInterval.start_min,
            ScheduleDraftInterval.id,
        )
    )
    return list(db.scalars(stmt).all())


def member_student_ids(db: Session, draft_id: str) -> list[str]:
    """Id учеников, уже состоящих в черновике."""
    return list(
        db.scalars(
            select(ScheduleDraftMember.student_id).where(
                ScheduleDraftMember.draft_id == draft_id
            )
        ).all()
    )


def interval_exists(
    db: Session, draft_id: str, weekday: int, start_min: int, end_min: int
) -> bool:
    """Есть ли уже точный дубль интервала в этом черновике.

    Пересечения разрешены, а точный дубль (тот же день и те же минуты) —
    ошибка формы на уровне сервиса, без ограничения в БД.
    """
    return (
        db.scalars(
            select(ScheduleDraftInterval.id).where(
                ScheduleDraftInterval.draft_id == draft_id,
                ScheduleDraftInterval.weekday == weekday,
                ScheduleDraftInterval.start_min == start_min,
                ScheduleDraftInterval.end_min == end_min,
            )
        ).first()
        is not None
    )
