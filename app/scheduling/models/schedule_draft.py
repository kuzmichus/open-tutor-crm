"""Модель «Черновик расписания».

Черновик — корневая сущность репетитора (как `groups` и
`tutor_unavailability`): у него нет цели, из которой можно вывести
владельца, поэтому `tutor_id` — отдельная колонка.

Статусов у черновика нет: это прикидка, из которой движок подбора
(TOCRM-81) ещё только построит расписание. Конвертации в группу или
уроки тоже нет — поля-заготовки под них не заводятся.
"""

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.common.constraints import sql_int_in
from app.database import Base
from app.lesson.models.lesson import LESSON_DURATIONS

# Границы состава. Максимальный размер — целевой размер группы для
# будущего разбиения (TOCRM-84): он ограничивает разбиение, а не сам
# черновик, поэтому участников сверх `max_members` можно добавлять.
MIN_MEMBERS = 1
MAX_MEMBERS_LIMIT = 10

# Занятий в неделю: 1–7 — осмысленный диапазон для цели планирования.
MIN_LESSONS_PER_WEEK = 1
MAX_LESSONS_PER_WEEK = 7

# Длина названия — как у группы (String(100)).
NAME_MAX_LENGTH = 100


class ScheduleDraft(Base):
    """Черновик расписания: параметры будущего подбора окон.

    `duration_min` — снимок дефолтной длительности профиля на момент
    создания: черновик хранит своё значение и от изменений настроек
    не зависит. Удаление репетитора каскадом уходит и состав, и
    интервалы черновика (CASCADE обеих FK).
    """

    __tablename__ = "schedule_drafts"
    __table_args__ = (
        CheckConstraint(
            "min_members BETWEEN 1 AND 10",
            name="ck_schedule_drafts_min_members",
        ),
        CheckConstraint(
            "max_members BETWEEN 1 AND 10",
            name="ck_schedule_drafts_max_members",
        ),
        # Нижняя граница не выше верхней: черновик с «мин. 5 — макс. 2»
        # не принимается и формой, и БД.
        CheckConstraint(
            "min_members <= max_members",
            name="ck_schedule_drafts_members_order",
        ),
        CheckConstraint(
            sql_int_in("duration_min", LESSON_DURATIONS),
            name="ck_schedule_drafts_duration",
        ),
        CheckConstraint(
            f"lessons_per_week BETWEEN {MIN_LESSONS_PER_WEEK} "
            f"AND {MAX_LESSONS_PER_WEEK}",
            name="ck_schedule_drafts_lessons_per_week",
        ),
    )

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
    min_members: Mapped[int] = mapped_column(Integer, nullable=False)
    max_members: Mapped[int] = mapped_column(Integer, nullable=False)
    # Снимок дефолтной длительности урока (мин): из закрытого списка
    # `LESSON_DURATIONS` модуля lesson.
    duration_min: Mapped[int] = mapped_column(Integer, nullable=False)
    lessons_per_week: Mapped[int] = mapped_column(Integer, nullable=False)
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
        return f"<ScheduleDraft id={self.id} name={self.name!r}>"
