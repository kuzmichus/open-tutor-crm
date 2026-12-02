"""Страница черновика расписания: два независимых списка с формами.

Ученики — по времени добавления, интервалы — по дню недели и времени
начала. Оба списка обновляются мгновенными htmx-действиями без кнопки
«Сохранить»: успех возвращает готовый партиал, ошибка — форму строки с
сообщением. Чужой черновик отвечает как отсутствующий (404).
"""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.scheduling.services.access import get_owned_schedule_draft, require_tutor_id
from app.scheduling.services.page_context import page_context
from app.scheduling.services.panel_context import draft_page_context
from app.templating import templates

router = APIRouter()


@router.get("/tutor/schedules/{draft_id}", response_class=HTMLResponse)
def draft_page(
    request: Request,
    draft_id: str,
    db: Session = Depends(get_db),
    tutor_id: str = Depends(require_tutor_id),
) -> HTMLResponse:
    """Карточка черновика; чужая отвечает как отсутствующая (404)."""
    draft = get_owned_schedule_draft(db, draft_id, tutor_id)
    context = page_context(
        db,
        tutor_id,
        **draft_page_context(db, tutor_id, draft),
    )
    return templates.TemplateResponse(request, "scheduling/draft.html", context)
