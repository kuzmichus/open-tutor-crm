"""Интервалы участника черновика: вложенный партиал под строкой состава.

Контейнер `member-intervals-{member_id}` уникален на участника, поэтому
GET-партиал возвращает только блок интервалов проверенного участника.
Сами действия добавления и удаления дополнительно шлют `schedule-changed`,
чтобы секция «Предложенные окна» сбросилась в подсказку; этот GET-партиал
события не шлёт — он ничего не меняет.
"""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.scheduling.services.access import (
    get_owned_member,
    get_owned_schedule_draft,
    require_tutor_id,
)
from app.scheduling.services.drafts import list_member_intervals
from app.scheduling.services.panel_context import member_intervals_context
from app.templating import templates

router = APIRouter()


@router.get(
    "/tutor/schedules/{draft_id}/members/{member_id}/intervals",
    response_class=HTMLResponse,
)
def interval_panel(
    request: Request,
    draft_id: str,
    member_id: str,
    db: Session = Depends(get_db),
    tutor_id: str = Depends(require_tutor_id),
) -> HTMLResponse:
    """Партиал интервалов участника; чужой черновик или участник — 404."""
    draft = get_owned_schedule_draft(db, draft_id, tutor_id)
    get_owned_member(db, draft, member_id)
    return templates.TemplateResponse(
        request,
        "scheduling/_intervals.html",
        member_intervals_context(
            draft, member_id, intervals=list_member_intervals(db, member_id)
        ),
    )
