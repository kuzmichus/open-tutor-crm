"""Расписание группы: активные серии и ближайшее занятие (TOCRM-86).

Вкладка «Расписание» модалки управления группой. Связи «серия → группа»
нет — она выводится через уроки серии, поэтому выборка серий идёт
подзапросом `DISTINCT series_id` по урокам группы: DISTINCT по
JSON-колонке слотов непереносим на PostgreSQL. Активная серия —
`until_date` не раньше сегодняшней даты в зоне педагога (сравнение дат в
зоне педагога, не UTC); `until_date = NULL` условием даты исключается
естественно. Статусы уроков серии на отбор не влияют, дубли слотов между
сериями не дедуплицируются — это правда данных.

«Ближайшее занятие» ищется независимо от серий: самый ранний урок группы
со статусом `planned` и началом строго позже текущего момента
(`starts_at > now`, сравнение в UTC; показ — в зоне педагога в шаблоне
через `lesson_date`/`lesson_time_span`/`lesson_status_label`). Группа
только с одиночными уроками показывает заглушку расписания и ближайшее
занятие.
"""

from dataclasses import dataclass
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.common.services.weekdays import WEEKDAY_LABELS
from app.group.models.group import Group
from app.lesson.models.lesson import Lesson
from app.lesson.models.lesson_series import LessonSeries
from app.common.services.tutor_time import now_utc, to_local

@dataclass(frozen=True)
class SeriesSlots:
    """Блок активной серии: интервал, дата окончания и слоты."""

    interval_weeks: int
    until_date: date | None
    # Слоты отсортированы по (день недели, время начала); время —
    # настенное «HH:MM» зоны педагога, показывается как есть.
    slots: list[dict[str, str | int]]

    @property
    def slot_lines(self) -> list[tuple[str, str, str]]:
        """Слоты для показа: (день недели, начало, окончание)."""
        return [
            (WEEKDAY_LABELS[slot["weekday"]], slot["start_time"], slot["end_time"])
            for slot in self.slots
        ]

@dataclass(frozen=True)
class GroupSchedule:
    """Содержимое панели расписания группы."""

    series: list[SeriesSlots]
    next_lesson: Lesson | None

def _sorted_slots(slots: list[dict]) -> list[dict]:
    """Копия слотов, упорядоченная по дню недели, затем по времени начала."""
    return sorted(slots, key=lambda s: (s["weekday"], s["start_time"]))

def list_active_series(db: Session, group: Group, today: date) -> list[SeriesSlots]:
    """Активные серии группы: `until_date >= today`, старые сверху.

    Связь серии с группой выводится через уроки (`series_id` +
    `group_id`), поэтому сперва уникальные `series_id` подзапросом,
    затем сами серии — DISTINCT по JSON-колонке слотов непереносим на
    PostgreSQL.
    """
    series_ids = db.scalars(
        select(Lesson.series_id)
        .where(Lesson.group_id == group.id, Lesson.series_id.is_not(None))
        .distinct()
    ).all()
    if not series_ids:
        return []
    series_rows = db.scalars(
        select(LessonSeries)
        .where(
            LessonSeries.id.in_(series_ids),
            LessonSeries.until_date >= today,
        )
        .order_by(LessonSeries.created_at)
    ).all()
    return [
        SeriesSlots(
            interval_weeks=series.interval_weeks,
            until_date=series.until_date,
            slots=_sorted_slots(series.slots),
        )
        for series in series_rows
    ]

def find_next_lesson(db: Session, group: Group, now) -> Lesson | None:
    """Самый ранний запланированный урок группы, строго в будущем."""
    return db.scalars(
        select(Lesson)
        .where(
            Lesson.group_id == group.id,
            Lesson.status == "planned",
            Lesson.starts_at > now,
        )
        .order_by(Lesson.starts_at)
        .limit(1)
    ).one_or_none()

def get_group_schedule(db: Session, group: Group, tutor) -> GroupSchedule:
    """Снимок панели: активные серии и ближайший занятие группы.

    Время берётся одним снимком `now_utc()`: локальная дата педагога для
    границы серий выводится из него же, чтобы панель не могла увидеть
    серию, истёкшую между двумя запросами «сейчас».
    """
    now = now_utc()
    today = to_local(now, tutor).date()
    return GroupSchedule(
        series=list_active_series(db, group, today),
        next_lesson=find_next_lesson(db, group, now),
    )
