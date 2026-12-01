"""Панель учеников черновика: партиал списка состава.

Отдаётся страницей и ответами мгновенных действий (добавление/удаление):
htmx подменяет контейнер `#draft-members` готовым партиалом. Без новых
HX-Trigger событий — список уже пришёл в ответе.
"""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.scheduling.services.access import get_owned_schedule_draft, require_tutor_id
from app.scheduling.services.panel_context import members_panel_context
from app.templating import templates

router = APIRouter()


@router.get("/tutor/schedules/{draft_id}/members", response_class=HTMLResponse)
def members_panel(
    request: Request,
    draft_id: str,
    db: Session = Depends(get_db),
    tutor_id: str = Depends(require_tutor_id),
) -> HTMLResponse:
    """Партиал списка учеников; чужой черновик — 404."""
    draft = get_owned_schedule_draft(db, draft_id, tutor_id)
    return templates.TemplateResponse(
        request,
        "scheduling/_members.html",
        members_panel_context(db, tutor_id, draft),
    )
