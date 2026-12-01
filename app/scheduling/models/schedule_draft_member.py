"""Модель «Участник черновика расписания».

Связка «черновик — ученик». Глобального ограничения на ученика нет:
один и тот же ученик может одновременно состоять в нескольких черновиках
(например, репетитор прикидывает два варианта разбиения). UNIQUE стоит
только на пару — как `uq_group_members_pair` у групп.
"""

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class ScheduleDraftMember(Base):
    """Ученик в черновике: уникальная пара «черновик + ученик».

    Удаление черновика или ученика каскадом удаляет строку: сами записи-
    родители не затрагиваются.
    """

    __tablename__ = "schedule_draft_members"
    __table_args__ = (
        UniqueConstraint(
            "draft_id", "student_id", name="uq_schedule_draft_members_pair"
        ),
    )

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid4()),
    )
    draft_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("schedule_drafts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    student_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("students.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )

    def __repr__(self) -> str:
        return (
            f"<ScheduleDraftMember id={self.id} draft_id={self.draft_id!r} "
            f"student_id={self.student_id!r}>"
        )
