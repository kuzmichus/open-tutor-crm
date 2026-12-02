"""Панель интервалов черновика: партиал списка доступных окон.

Отдаётся страницей и ответами мгновенных действий: htmx подменяет
контейнер `#draft-intervals` готовым партиалом. Сами действия добавления
и удаления дополнительно шлют `schedule-changed`, чтобы секция
«Предложенные окна» сбросилась в подсказку; этот GET-партиал события не
шлёт — он ничего не меняет.
"""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.scheduling.services.access import get_owned_schedule_draft, require_tutor_id
from app.scheduling.services.drafts import list_intervals
from app.scheduling.services.panel_context import intervals_panel_context
from app.templating import templates

router = APIRouter()


@router.get("/tutor/schedules/{draft_id}/intervals", response_class=HTMLResponse)
def interval_panel(
    request: Request,
    draft_id: str,
    db: Session = Depends(get_db),
    tutor_id: str = Depends(require_tutor_id),
) -> HTMLResponse:
    """Партиал списка интервалов; чужой черновик — 404."""
    draft = get_owned_schedule_draft(db, draft_id, tutor_id)
    return templates.TemplateResponse(
        request,
        "scheduling/_intervals.html",
        intervals_panel_context(draft, intervals=list_intervals(db, draft.id)),
    )
