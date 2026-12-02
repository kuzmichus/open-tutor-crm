"""Шапка карточки черновика: партиал названия и параметров.

Отдаётся страницей и по событию `schedule-saved`: после сохранения
полей черновика шапка перезапрашивается вместе с панелями состава и
интервалов, иначе название и строка параметров оставались бы прежними
до перезагрузки страницы.
"""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.scheduling.services.access import get_owned_schedule_draft, require_tutor_id
from app.scheduling.services.panel_context import draft_header_context
from app.templating import templates

router = APIRouter()


@router.get("/tutor/schedules/{draft_id}/header", response_class=HTMLResponse)
def draft_header(
    request: Request,
    draft_id: str,
    db: Session = Depends(get_db),
    tutor_id: str = Depends(require_tutor_id),
) -> HTMLResponse:
    """Партиал шапки черновика; чужой черновик — 404."""
    draft = get_owned_schedule_draft(db, draft_id, tutor_id)
    return templates.TemplateResponse(
        request,
        "scheduling/_header.html",
        draft_header_context(draft),
    )
