"""Модель «Интервал доступности участника черновика расписания».

Интервал — день недели и отрезок времени в целых минутах от полуночи.
Ввод и вывод — строками HH:MM (`input[type=time]`), хранение — минутами:
сравнение и сортировка по числу дешевле и точнее разбора строк.

Интервал принадлежит участнику черновика (`member_id` FK CASCADE):
удаление участника уносит его интервалы, а запись ученика — через
строку участника, без отдельной связи. Черновик выводится через
участника, денормализованной колонки `draft_id` нет.

Пересечения интервалов у одного участника разрешены (черновик —
прикидка, ученики «плавают» между окнами), а точный дубль у этого
участника отклоняет форма на уровне сервиса — без ограничения в БД.
Поэтому у таблицы только CHECK на диапазоны, без UNIQUE.
"""

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.common.services.weekdays import MAX_WEEKDAY, MIN_WEEKDAY
from app.database import Base

# Минуты от полуночи: 0:00 = 0, 23:59 = 1439.
MIN_MINUTE_OF_DAY = 0
MAX_MINUTE_OF_DAY = 1439


class ScheduleDraftInterval(Base):
    """Интервал доступности в черновике: «Пн, 16:00–18:00».

    `end_min > start_min` — интервал через полночь не поддерживается:
    отрезок принадлежит одному дню, и «22:00–02:00» пришлось бы дробить
    на два интервала (это делает пользователь).
    """

    __tablename__ = "schedule_draft_intervals"
    __table_args__ = (
        CheckConstraint(
            f"weekday BETWEEN {MIN_WEEKDAY} AND {MAX_WEEKDAY}",
            name="ck_schedule_draft_intervals_weekday",
        ),
        CheckConstraint(
            f"start_min BETWEEN {MIN_MINUTE_OF_DAY} AND {MAX_MINUTE_OF_DAY}",
            name="ck_schedule_draft_intervals_start",
        ),
        CheckConstraint(
            f"end_min BETWEEN {MIN_MINUTE_OF_DAY} AND {MAX_MINUTE_OF_DAY}",
            name="ck_schedule_draft_intervals_end",
        ),
        CheckConstraint(
            "end_min > start_min",
            name="ck_schedule_draft_intervals_order",
        ),
    )

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid4()),
    )
    member_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("schedule_draft_members.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    weekday: Mapped[int] = mapped_column(Integer, nullable=False)
    start_min: Mapped[int] = mapped_column(Integer, nullable=False)
    end_min: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )

    def __repr__(self) -> str:
        return (
            f"<ScheduleDraftInterval id={self.id} member_id={self.member_id!r} "
            f"weekday={self.weekday} {self.start_min}-{self.end_min}>"
        )
