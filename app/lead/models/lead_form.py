"""Модель настраиваемой публичной формы заявки.

Семь полей формы фиксированы по составу и порядку (design.md D1), но их
видимость, подпись и обязательность настраиваются репетитором. Конфигурация
хранится целым JSON-списком: это один объект настроек формы, который
удобно читать и валидировать в одном сервисе.
"""

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import JSON, DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

# Стабильные ключи полей в фиксированном порядке из требования спеки.
LEAD_FIELD_KEYS = (
    "student_name",
    "parent_name",
    "student_phone",
    "parent_phone",
    "email",
    "call_time",
    "messenger",
)

# Подписи по умолчанию: используются в публичной форме и снимке заявки,
# когда репетитор оставил подпись поля пустой.
LEAD_FIELD_LABELS = {
    "student_name": "Имя ученика",
    "parent_name": "Имя родителя",
    "student_phone": "Телефон ученика",
    "parent_phone": "Телефон родителя",
    "email": "Почта",
    "call_time": "Удобное время для созвона",
    "messenger": "Предпочитаемый мессенджер",
}

# Значения новой формы: все семь полей видимы, обязательны имя и телефон
# ученика, остальные необязательны.
LEAD_FORM_FIELD_DEFAULTS = tuple(
    {
        "key": key,
        "visible": True,
        "label": LEAD_FIELD_LABELS[key],
        "required": key in ("student_name", "student_phone"),
    }
    for key in LEAD_FIELD_KEYS
)


class LeadForm(Base):
    """Форма сбора заявок, принадлежащая репетитору."""

    __tablename__ = "lead_forms"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid4()),
    )
    tutor_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("tutors.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    # Список объектов {"key", "visible", "label", "required"} в порядке
    # LEAD_FIELD_KEYS. Нормализацию и проверку делает сервис полей.
    fields: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
        nullable=False,
    )

    def __repr__(self) -> str:
        return f"<LeadForm id={self.id} name={self.name!r}>"
