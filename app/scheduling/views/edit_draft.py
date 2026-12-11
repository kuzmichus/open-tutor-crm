"""Модалка редактирования черновика: все поля с текущими значениями.

В редактировании меняются название, мин./макс. состав, длительность и
занятий в неделю — то же, что и при создании. Чужой черновик — 404.
Запрос без `HX-Request` получает полноценную страницу формы.
"""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.common.responses import is_htmx
from app.database import get_db
from app.scheduling.services.access import get_owned_schedule_draft, require_tutor_id
from app.scheduling.services.draft_form import draft_to_form
from app.scheduling.services.page_context import page_context
from app.scheduling.services.panel_context import (
    EDIT_DRAFT_TITLE,
    draft_form_context,
)
from app.templating import templates

router = APIRouter()


@router.get("/tutor/schedules/{draft_id}/edit", response_class=HTMLResponse)
def edit_draft_modal(
    request: Request,
    draft_id: str,
    db: Session = Depends(get_db),
    tutor_id: str = Depends(require_tutor_id),
) -> HTMLResponse:
    """Модалка редактирования; чужой черновик отвечает как отсутствующий."""
    draft = get_owned_schedule_draft(db, draft_id, tutor_id)
    context = draft_form_context(
        db,
        tutor_id,
        form=draft_to_form(draft),
        action=f"/tutor/schedules/{draft.id}",
        title=EDIT_DRAFT_TITLE,
        subtitle=draft.name,
        draft=draft,
        cancel_url=f"/tutor/schedules/{draft.id}",
    )
    if is_htmx(request):
        return templates.TemplateResponse(
            request, "scheduling/_draft_form.html", context
        )
    # Страница без JS: форма на месте модалки, «Отмена» — ссылка.
    return templates.TemplateResponse(
        request,
        "scheduling/form_page.html",
        page_context(db, tutor_id, standalone=True, **context),
    )
