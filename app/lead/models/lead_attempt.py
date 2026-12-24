"""Счётчик попыток отправки публичной формы заявки (design.md D8).

Повторяет механизм ограничения частоты броней: ключ — sha256 от
идентификатора формы и адреса сокета клиента, окно фиксированное,
счётчик увеличивается только после успешной валидации. Своя таблица не
смешивает лимиты форм с лимитами окон записи.
"""

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import DateTime, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

# Окно подсчёта, лимит заявок в нём и срок хранения счётчиков.
LEAD_ATTEMPT_WINDOW_MIN = 10
LEAD_ATTEMPT_LIMIT = 5
LEAD_ATTEMPT_RETENTION_HOURS = 24


class LeadAttempt(Base):
    """Счётчик заявок по ключу «форма + отпечаток клиента» за окно времени."""

    __tablename__ = "lead_attempts"
    __table_args__ = (
        UniqueConstraint("key", "window_start", name="uq_lead_attempts_key"),
    )

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid4()),
    )
    # sha256 в hex — 64 символа; сам id формы и адрес клиента не хранятся.
    key: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    window_start: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        index=True,
    )
    count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )

    def __repr__(self) -> str:
        return (
            f"<LeadAttempt key={self.key[:8]}… "
            f"window_start={self.window_start!r} count={self.count}>"
        )
