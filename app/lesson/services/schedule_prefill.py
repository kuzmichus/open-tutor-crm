"""Серверное предзаполнение формы урока из предложенного окна (TOCRM-83/84).

Кнопка «Создать занятия» открывает стандартную страницу
`GET /tutor/lessons/new` с query: `group_id`, `draft_id`, повторяющиеся
`slot` (`weekday:start_min`) и `member_ids`. Старый режим с одним
`weekday`/`start_min` сохранён: страницы, открытые до обновления, должны
продолжать работать. Из query собираются данные формы:

- цель — созданная группа, тип «Групповой»;
- панель расписания — слоты `{weekday, start_time, end_time}` с
  локальными часами: конец слота — начало + `draft.duration_min` (в зоне
  педагога), не ширина окна;
- `interval_weeks = 1`, длительность — `draft.duration_min`;
- дата окончания — ближайшая **строго** будущая четверть; настройки не
  заполнены — поле остаётся пустым;
- дата начала — самое раннее из ближайших будущих вхождений всех слотов:
  остальные слоты серии начинаются не раньше неё.

`member_ids` переносятся скрытыми полями формы: по ним после полной серии
адресно очищается состав черновика. Невалидные id отбрасываются — форма
не должна ломаться из-за мусора в query.

`group_id` и `draft_id` проверяются на владельца: чужие и несуществующие
значения игнорируются — предзаполнение это удобство, а не источник
истины. Битый слот отменяет предзаполнение целиком (иначе серия ушла бы
не по тем окнам). 404 доступа (нет сессии) не глушится: LoginRequired
прерывает запрос до рендера.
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
from app.scheduling.services.drafts import member_student_ids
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


def _slot_times(draft: ScheduleDraft, start_min: int) -> tuple[time, time]:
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


def _parse_slot(raw: str) -> tuple[int, int] | None:
    """Слот `weekday:start_min`; None — битый формат или диапазон."""
    weekday_raw, separator, start_raw = raw.partition(":")
    if not separator:
        return None
    try:
        weekday = int(weekday_raw)
        start_min = int(start_raw)
    except ValueError:
        return None
    if not 0 <= weekday <= 6 or not 0 <= start_min < 24 * 60:
        return None
    return weekday, start_min


def _parse_slots(
    raw_slots: list[str] | None,
    weekday: str | None,
    start_min: str | None,
) -> list[tuple[int, int]] | None:
    """Слоты из query: повторяющиеся `slot` или старые `weekday`/`start_min`.

    None — предзаполнение неприменимо: слотов нет или хотя бы один битый.
    """
    if raw_slots:
        parsed: list[tuple[int, int]] = []
        for raw in raw_slots:
            slot = _parse_slot(raw)
            if slot is None:
                return None
            parsed.append(slot)
        return parsed or None
    if weekday is None or start_min is None:
        return None
    slot = _parse_slot(f"{weekday}:{start_min}")
    return [slot] if slot is not None else None


def window_prefill(
    db: Session,
    tutor: Tutor,
    *,
    group_id: str | None,
    draft_id: str | None,
    weekday: str | None = None,
    start_min: str | None = None,
    slots: list[str] | None = None,
    member_ids: list[str] | None = None,
) -> dict | None:
    """Данные формы урока из query перехода «Создать занятия».

    Возвращает None, если что-то из звена не разрешилось: неполный или
    мусорный query, чужая/несуществующая группа или черновик (чужой
    неотличим от несуществующего — данные не раскрываются). Форма
    открывается обычной: сохранение урока не зависит от предзаполнения.
    """
    if not group_id or not draft_id:
        return None

    parsed_slots = _parse_slots(slots, weekday, start_min)
    if parsed_slots is None:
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

    # Группа — только своя: чужой id неотличим от несуществующего.
    group = db.scalars(
        select(Group).where(Group.id == group_id, Group.tutor_id == tutor.id)
    ).one_or_none()
    if group is None:
        return None

    now = now_local(tutor)
    form_slots: list[dict] = []
    starts: list[datetime] = []
    for weekday_value, start_min_value in sorted(parsed_slots):
        start_time, end_time = _slot_times(draft, start_min_value)
        starts.append(_nearest_future_moment(now, weekday_value, start_time))
        form_slots.append(
            {
                "weekday": weekday_value,
                "start_time": start_time.strftime("%H:%M"),
                "end_time": end_time.strftime("%H:%M"),
            }
        )

    # Скрытые member_ids — только реальные участники черновика: мусор в
    # query не должен попадать в форму и в последующую очистку.
    draft_members = set(member_student_ids(db, draft.id))
    cleaned_members = [
        student_id
        for student_id in (member_ids or [])
        if student_id in draft_members
    ]

    return {
        "group_id": group.id,
        "draft_id": draft.id,
        "student_id": None,
        "type": "group",
        "duration_min": draft.duration_min,
        "repeat": True,
        "interval_weeks": 1,
        "until_date": nearest_strict_future_quarter(db, tutor),
        # Самое раннее будущее вхождение среди всех слотов: остальные
        # слоты серии начинаются не раньше него.
        "starts_at": to_utc(min(starts), tutor),
        "slots": form_slots,
        "member_ids": cleaned_members,
    }
