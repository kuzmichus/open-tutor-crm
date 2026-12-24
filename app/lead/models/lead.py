"""Модель полученной заявки (лида).

У заявки нет собственной колонки `tutor_id`: владелец однозначно выводится
через форму (design.md D1), поэтому выборки списка и доступа идут с JOIN
`lead_forms`. Снимок видимых полей и их подписей лежит в JSON и не зависит
от последующих правок формы.
"""

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKey,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.common.constraints import sql_string_in
from app.database import Base

# Закрытый список статусов заявки (AGENTS.md, п. 10).
LEAD_STATUSES = ("new", "processed")
LEAD_STATUS_LABELS = {
    "new": "Новая",
    "processed": "Обработанная",
}


class Lead(Base):
    """Заявка, отправленная через публичную форму."""

    __tablename__ = "leads"
    __table_args__ = (
        CheckConstraint(
            sql_string_in("status", LEAD_STATUSES),
            name="ck_leads_status",
        ),
    )

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid4()),
    )
    form_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("lead_forms.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Снимок видимых полей: [{"key", "label", "value"}] в порядке формы.
    fields: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    # Внутренний комментарий репетитора; в публичной форме его нет.
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(10),
        nullable=False,
        default="new",
    )
    # Связь с созданным учеником. SET NULL сохраняет заявку, если ученика
    # позже удалили.
    student_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("students.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )

    def __repr__(self) -> str:
        return f"<Lead id={self.id} form_id={self.form_id} status={self.status!r}>"
