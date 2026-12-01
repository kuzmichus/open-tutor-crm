"""Сохранение полей черновика: все параметры формы.

Успех закрывает модалку событием `schedule-saved`; сетка списка
перезапрашивается. На странице черновика то же событие перезапрашивает
обе панели (состав и интервалы) — поля могли повлиять на подписи.
"""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.common.responses import saved_response
from app.database import get_db
from app.scheduling.services.access import get_owned_schedule_draft, require_tutor_id
from app.scheduling.services.draft_form import form_from_data, parse_draft_form
from app.scheduling.services.draft_writer import update_draft
from app.scheduling.services.panel_context import (
    EDIT_DRAFT_TITLE,
    draft_form_context,
)
from app.templating import templates

router = APIRouter()


def _form_response(
    request: Request,
    db: Session,
    tutor_id: str,
    draft,
    data: dict,
    errors: list[str],
) -> HTMLResponse:
    """Повторная отрисовка модалки редактирования с ошибками."""
    context = draft_form_context(
        db,
        tutor_id,
        form=form_from_data(data),
        action=f"/tutor/schedules/{draft.id}",
        title=EDIT_DRAFT_TITLE,
        subtitle=draft.name,
        errors=errors,
        draft=draft,
    )
    return templates.TemplateResponse(request, "scheduling/_draft_form.html", context)


@router.post("/tutor/schedules/{draft_id}", response_class=HTMLResponse)
async def update_draft_view(
    request: Request,
    draft_id: str,
    db: Session = Depends(get_db),
    tutor_id: str = Depends(require_tutor_id),
):
    """Применяет изменения черновика; чужой черновик — 404."""
    draft = get_owned_schedule_draft(db, draft_id, tutor_id)
    form = await request.form()
    data, errors = parse_draft_form(form)

    if not errors:
        errors = update_draft(db, draft, data)

    if errors:
        return _form_response(request, db, tutor_id, draft, data, errors)

    return saved_response(
        request, "schedule-saved", f"/tutor/schedules/{draft.id}"
    )
