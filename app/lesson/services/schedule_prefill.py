"""Серверное предзаполнение формы урока из предложенного окна (TOCRM-83).

Кнопка «Создать занятия» открывает стандартную страницу
`GET /tutor/lessons/new` с query: `group_id`, `draft_id`, `weekday`,
`start_min`. Из них собираются данные формы:

- цель — созданная группа, тип «Групповой»;
- панель расписания — один слот `{weekday, start_time, end_time}` с
  локальными часами: конец слота — начало + `draft.duration_min` (в зоне
  педагога), не ширина окна: длительность урока должна совпасть с
  черновиком, а не с метрикой ранжирования;
- `interval_weeks = 1`, длительность — `draft.duration_min`;
- дата окончания — ближайшая **строго** будущая четверть; настройки не
  заполнены — поле остаётся пустым (сохранение без даты блокирует
  штатная валидация, бессрочные серии вне задачи);
- дата начала — ближайший будущий день недели слота: сегодня с
  прошедшим (или текущим) временем переносится на следующую неделю;
  считается на сервере в зоне педагога, результат — UTC.

`group_id` и `draft_id` проверяются на владельца: чужие и несуществующие
значения игнорируются — предзаполнение это удобство, а не источник
истины, сохранение урока ломаться не должно. 404 доступа (нет сессии)
не глушится: LoginRequired прерывает запрос до рендера.
"""

from datetime import datetime, time, timedelta

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.common.services.tutor_time import now_local, to_utc
from app.group.models.group import Group
from app.lesson.services.until_presets import nearest_strict_future_quarter
from app.scheduling.models.schedule_draft import ScheduleDraft
from app.scheduling.services.access import get_owned_schedule_draft
from app.tutor.models.tutor import Tutor


def _nearest_future_moment(now: datetime, weekday: int, start: time) -> datetime:
    """Ближайший день `weekday` с началом слота строго в будущем.

    Совпадающий по дню недели день с прошедшим (или текущим) моментом
    переносится на следующую неделю: серия не должна начинаться в
    прошлом. Возвращает aware-значение в зоне педагога.
    """
    candidate = now.replace(
        hour=start.hour, minute=start.minute, second=0, microsecond=0
    )
    days_ahead = (weekday - candidate.weekday()) % 7
    candidate += timedelta(days=days_ahead)
    if candidate <= now:
        candidate += timedelta(weeks=1)
    return candidate


def _slot_times(
    draft: ScheduleDraft, start_min: int
) -> tuple[time, time]:
    """Локальные начало и конец слота из минут и длительности черновика.

    Конец считается как начало + `duration_min` и при переходе через
    полночь заворачивается по модулю суток: окно не должно сужать урок
    (ТЗ: «если ширина окна меньше длительности — не блокировать»), а
    `input[type=time]` не принимает значение «24:00».
    """
    start = time(hour=start_min // 60, minute=start_min % 60)
    end_minute = (start_min + draft.duration_min) % (24 * 60)
    end = time(hour=end_minute // 60, minute=end_minute % 60)
    return start, end


def window_prefill(
    db: Session,
    tutor: Tutor,
    *,
    group_id: str | None,
    draft_id: str | None,
    weekday: str | None,
    start_min: str | None,
) -> dict | None:
    """Данные формы урока из query перехода «Создать занятия».

    Возвращает None, если что-то из звена не разрешилось: неполный или
    мусорный query, чужая/несуществующая группа или черновик (чужой
    неотличим от несуществующего — данные не раскрываются). Форма
    открывается обычной: сохранение урока не зависит от предзаполнения.
    """
    if not group_id or not draft_id:
        return None

    try:
        draft = get_owned_schedule_draft(db, draft_id, tutor.id)
    except HTTPException:
        # Чужой/несуществующий черновик: предзаполнение не применяется.
        # Прочие исключения (БД) не глушим — предзаполнение не должно
        # маскировать реальную ошибку.
        return None
    if draft is None:
        return None

    try:
        weekday_value = int(weekday or "")
        start_min_value = int(start_min or "")
    except ValueError:
        return None
    if not 0 <= weekday_value <= 6 or not 0 <= start_min_value < 1440:
        return None

    # Группа — только своя: чужой id неотличим от несуществующего.
    group = db.scalars(
        select(Group).where(Group.id == group_id, Group.tutor_id == tutor.id)
    ).one_or_none()
    if group is None:
        return None

    start_time, end_time = _slot_times(draft, start_min_value)
    starts_local = _nearest_future_moment(now_local(tutor), weekday_value, start_time)

    return {
        "group_id": group.id,
        "draft_id": draft.id,
        "student_id": None,
        "type": "group",
        "duration_min": draft.duration_min,
        "repeat": True,
        "interval_weeks": 1,
        "until_date": nearest_strict_future_quarter(db, tutor),
        "starts_at": to_utc(starts_local, tutor),
        # Формат D1 (тот же, что в `lesson_series.slots`): локальные часы.
        "slots": [
            {
                "weekday": weekday_value,
                "start_time": start_time.strftime("%H:%M"),
                "end_time": end_time.strftime("%H:%M"),
            }
        ],
    }
