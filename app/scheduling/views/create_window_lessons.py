"""POST «Создать занятия» на предложенном окне черновика (TOCRM-83).

Мутация — отдельным POST-действием, а не hx-get: открытие формы урока —
обычный GET без побочных эффектов. Вьюха создаёт группу из состава
черновика и отвечает 303 на `GET /tutor/lessons/new` с предзаполнением
(group_id, draft_id, weekday, start_min) — обычная навигация, работает
и без JS.

Чужой черновик отвечает как отсутствующий (404): существование чужой
записи не раскрывается (правило AGENTS.md про изоляцию). Некорректные
weekday/start_min — мусор от устаревшей страницы, а не окно подбора:
тоже 404, ничего не создаётся.

Пустой состав не создаёт группу без участников: штатная валидация
состава её не пропустила бы, а пользователь увидел бы непонятную
ошибку. Ответ — 303 обратно на страницу черновика.
"""

from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.common.access import require_tutor_id
from app.common.services.weekdays import MAX_WEEKDAY, MIN_WEEKDAY
from app.database import get_db
from app.scheduling.models.schedule_draft_interval import (
    MAX_MINUTE_OF_DAY,
    MIN_MINUTE_OF_DAY,
)
from app.scheduling.models.schedule_draft_member import ScheduleDraftMember
from app.scheduling.services.access import get_owned_schedule_draft
from app.scheduling.services.window_lessons import create_group_from_draft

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


@router.post("/tutor/schedules/{draft_id}/create-lessons")
async def create_window_lessons(
    request: Request,
    draft_id: str,
    db: Session = Depends(get_db),
    tutor_id: str = Depends(require_tutor_id),
) -> RedirectResponse:
    """Создаёт группу из черновика и редиректит на форму урока."""
    draft = get_owned_schedule_draft(db, draft_id, tutor_id)

    values = await request.form()
    window = _parse_window(
        str(values.get("weekday", "")), str(values.get("start_min", ""))
    )
    if window is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    weekday_value, start_min_value = window

    has_members = (
        db.scalars(
            select(ScheduleDraftMember.id).where(
                ScheduleDraftMember.draft_id == draft.id
            )
        ).first()
        is not None
    )
    if not has_members:
        return RedirectResponse(
            f"/tutor/schedules/{draft.id}", status_code=303
        )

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
