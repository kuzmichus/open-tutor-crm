"""POST «Создать занятия» на предложенном окне черновика (TOCRM-83/84).

Мутация — отдельным POST-действием, а не hx-get: открытие формы урока —
обычный GET без побочных эффектов. Вьюха поддерживает два режима:

- старый (TOCRM-83): без `member_ids` — группа из всего состава по одному
  окну `weekday`/`start_min`;
- авторазбиение (TOCRM-84): повторяющиеся `member_ids` и `slot`
  (`weekday:start_min`) — группа из выбранной подгруппы.

В новом режиме присланные слоты пересчитываются тем же `plan_windows` и
сверяются с отправленными: устаревшая страница не должна создавать
группу по окнам, которых уже нет. Расхождение — 303 обратно в черновик с
`split_error=changed` без записи. Структурный мусор (смешение режимов,
пустые/дублирующиеся id, битый слот, размер вне `[min, max]`) — 404, как
и чужой черновик: ничего не создаётся.

Ответ — 303 на `GET /tutor/lessons/new` с предзаполнением (обычная
навигация, работает и без JS).
"""

from urllib.parse import quote, urlencode

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.common.access import require_tutor_id
from app.common.services.weekdays import MAX_WEEKDAY, MIN_WEEKDAY
from app.database import get_db
from app.scheduling.models.schedule_draft import ScheduleDraft
from app.scheduling.models.schedule_draft_interval import (
    MAX_MINUTE_OF_DAY,
    MIN_MINUTE_OF_DAY,
)
from app.scheduling.services.access import get_owned_schedule_draft
from app.scheduling.services.drafts import member_student_ids
from app.scheduling.services.plan_windows import plan_windows
from app.scheduling.services.split_data import (
    intersect_free_for,
    split_snapshot,
)
from app.scheduling.services.window_lessons import (
    create_group_from_draft,
    next_group_name,
)

router = APIRouter()

LESSON_NEW_URL = "/tutor/lessons/new"

# Форма окна в тех же диапазонах, что и у движка подбора; конец слота и
# длительность в query не передаются — форма урока читает их из черновика
# в БД и не доверяет query бизнес-значениям.
_MIN_START = MIN_MINUTE_OF_DAY
_MAX_START = MAX_MINUTE_OF_DAY


def _parse_window(weekday: str, start_min: str) -> tuple[int, int] | None:
    """Окно из строк формы либо None (мусор вне диапазонов движка)."""
    try:
        weekday_value = int(weekday)
        start_min_value = int(start_min)
    except ValueError:
        return None
    if not MIN_WEEKDAY <= weekday_value <= MAX_WEEKDAY:
        return None
    if not _MIN_START <= start_min_value <= _MAX_START:
        return None
    return weekday_value, start_min_value


def _parse_slot(raw: str) -> tuple[int, int] | None:
    """Слот `weekday:start_min` либо None (неверный формат или диапазон)."""
    weekday_raw, separator, start_raw = raw.partition(":")
    if not separator:
        return None
    return _parse_window(weekday_raw, start_raw)


def _parse_member_ids(raw_values: list[str]) -> list[str] | None:
    """Проверенные id подгруппы без дублей; None — структурная ошибка.

    Пустое значение, дубль или пустой список — 404: POST с `member_ids`
    не должен молча превращаться в legacy-очистку всего состава.
    """
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in raw_values:
        value = raw.strip()
        if not value or value in seen:
            return None
        seen.add(value)
        cleaned.append(value)
    return cleaned or None


def _parse_slots(raw_values: list[str]) -> list[tuple[int, int]] | None:
    """Проверенные слоты без дублей; None — структурная ошибка."""
    slots: list[tuple[int, int]] = []
    seen: set[tuple[int, int]] = set()
    for raw in raw_values:
        slot = _parse_slot(raw.strip())
        if slot is None or slot in seen:
            return None
        seen.add(slot)
        slots.append(slot)
    return slots or None


def _subgroup_changed(
    db: Session,
    draft: ScheduleDraft,
    member_ids: list[str],
    slots: list[tuple[int, int]],
) -> bool:
    """Разошёлся ли присланный набор слотов с пересчитанным планом.

    Сверяются только множества пар `(weekday, start_min)`: экран и POST
    используют один и тот же `plan_windows`, поэтому совпадение означает,
    что окна ещё свободны. Состав с текущим «лучшим» предложением движка
    не сверяется — валидный явный выбор принимается.
    """
    snapshot = split_snapshot(db, draft)
    free = intersect_free_for(snapshot.free_by_member_by_date, member_ids)
    recomputed = plan_windows(free, draft.duration_min, draft.lessons_per_week)
    actual = {(window.weekday, window.start_min) for window in recomputed}
    return not actual or actual != set(slots)


def _lesson_new_url(
    group_id: str,
    draft_id: str,
    slots: list[tuple[int, int]],
    member_ids: list[str],
) -> str:
    """Адрес формы урока с повторяющимися `slot` и `member_ids`."""
    params: list[tuple[str, str]] = [
        ("group_id", group_id),
        ("draft_id", draft_id),
    ]
    params.extend(("slot", f"{weekday}:{start_min}") for weekday, start_min in slots)
    params.extend(("member_ids", student_id) for student_id in member_ids)
    return f"{LESSON_NEW_URL}?{urlencode(params)}"


@router.post("/tutor/schedules/{draft_id}/create-lessons")
async def create_window_lessons(
    request: Request,
    draft_id: str,
    db: Session = Depends(get_db),
    tutor_id: str = Depends(require_tutor_id),
) -> RedirectResponse:
    """Создаёт группу из подгруппы (или всего состава) и ведёт на форму."""
    draft = get_owned_schedule_draft(db, draft_id, tutor_id)

    values = await request.form()
    raw_member_ids = values.getlist("member_ids")
    if not raw_member_ids:
        return _legacy_create(draft, values, db, tutor_id)
    return _subgroup_create(draft, raw_member_ids, values, db, tutor_id)


def _legacy_create(
    draft: ScheduleDraft,
    values,
    db: Session,
    tutor_id: str,
) -> RedirectResponse:
    """Прежний режим TOCRM-83: группа из всего состава по одному окну."""
    window = _parse_window(
        str(values.get("weekday", "")), str(values.get("start_min", ""))
    )
    if window is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    weekday_value, start_min_value = window

    if not member_student_ids(db, draft.id):
        return RedirectResponse(f"/tutor/schedules/{draft.id}", status_code=303)

    group, errors = create_group_from_draft(db, draft, tutor_id)
    if group is None:
        # Штатная валидация группы не прошла: группа не создана частично,
        # состав черновика не тронут. Ошибку не скрываем — возвращаемся на
        # карточку черновика с сообщением, иначе кнопка «молча не работает».
        message = " ".join(errors) or "Не удалось создать группу из черновика."
        return RedirectResponse(
            f"/tutor/schedules/{draft.id}?create_error={quote(message)}",
            status_code=303,
        )

    return RedirectResponse(
        f"{LESSON_NEW_URL}?group_id={group.id}&draft_id={draft.id}"
        f"&weekday={weekday_value}&start_min={start_min_value}",
        status_code=303,
    )


def _subgroup_create(
    draft: ScheduleDraft,
    raw_member_ids: list[str],
    values,
    db: Session,
    tutor_id: str,
) -> RedirectResponse:
    """Новый режим TOCRM-84: группа из выбранной подгруппы."""
    # Смешение режимов — мусор от устаревшей страницы: непонятно, какой
    # набор слотов главный. Ничего не создаём.
    if "weekday" in values or "start_min" in values:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)

    member_ids = _parse_member_ids(raw_member_ids)
    if member_ids is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)

    slots = _parse_slots(values.getlist("slot"))
    if slots is None or len(slots) != draft.lessons_per_week:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)

    current_ids = set(member_student_ids(db, draft.id))
    if any(student_id not in current_ids for student_id in member_ids):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    if not draft.min_members <= len(member_ids) <= draft.max_members:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)

    if _subgroup_changed(db, draft, member_ids, slots):
        return RedirectResponse(
            f"/tutor/schedules/{draft.id}?run=1&split_error=changed",
            status_code=303,
        )

    group, errors = create_group_from_draft(
        db,
        draft,
        tutor_id,
        student_ids=member_ids,
        name=next_group_name(db, draft),
    )
    if group is None:
        message = " ".join(errors) or "Не удалось создать группу из черновика."
        return RedirectResponse(
            f"/tutor/schedules/{draft.id}?create_error={quote(message)}",
            status_code=303,
        )

    return RedirectResponse(
        _lesson_new_url(group.id, draft.id, slots, member_ids),
        status_code=303,
    )
