"""Модалка создания черновика расписания.

Форма открывается в контейнере `#modal` (как «Новая группа»). Поле
«Длительность» предзаполняется снимком `default_lesson_duration` из
настроек профиля: при первом сохранении значение фиксируется в черновике.
"""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.scheduling.services.access import require_tutor_id
from app.scheduling.services.draft_form import empty_draft_form
from app.scheduling.services.draft_writer import default_duration
from app.scheduling.services.panel_context import (
    NEW_DRAFT_SUBTITLE,
    NEW_DRAFT_TITLE,
    draft_form_context,
)
from app.templating import templates

router = APIRouter()


@router.get("/tutor/schedules/new", response_class=HTMLResponse)
def new_draft_form(
    request: Request,
    db: Session = Depends(get_db),
    tutor_id: str = Depends(require_tutor_id),
) -> HTMLResponse:
    """Пустая форма создания для вставки в `#modal`."""
    context = draft_form_context(
        db,
        tutor_id,
        form=empty_draft_form(default_duration(db, tutor_id)),
        action="/tutor/schedules",
        title=NEW_DRAFT_TITLE,
        subtitle=NEW_DRAFT_SUBTITLE,
    )
    return templates.TemplateResponse(request, "scheduling/_draft_form.html", context)
