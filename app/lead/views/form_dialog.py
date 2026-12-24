"""Диалоги создания и редактирования формы заявки (GET, `#modal`)."""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.lead.services.access import (
    LoginRequired,
    get_owned_form,
    require_tutor_id,
)
from app.lead.services.form_dialog import form_dialog_context
from app.templating import templates
from app.tutor.models.tutor import Tutor

router = APIRouter()


def _base_url(request: Request) -> str:
    """Адрес origin текущего запроса для абсолютной ссылки формы."""
    return str(request.base_url)


@router.get("/tutor/leads/forms/new", response_class=HTMLResponse)
def new_form_dialog(
    request: Request,
    db: Session = Depends(get_db),
    tutor_id: str = Depends(require_tutor_id),
) -> HTMLResponse:
    """Пустой диалог новой формы с семью полями по умолчанию."""
    tutor = db.get(Tutor, tutor_id)
    if tutor is None:
        raise LoginRequired()
    return templates.TemplateResponse(
        request,
        "lead/_form_dialog.html",
        form_dialog_context(_base_url(request)),
    )


@router.get(
    "/tutor/leads/forms/{form_id}/edit", response_class=HTMLResponse
)
def edit_form_dialog(
    form_id: str,
    request: Request,
    db: Session = Depends(get_db),
    tutor_id: str = Depends(require_tutor_id),
) -> HTMLResponse:
    """Диалог правки своей формы; чужая и несуществующая — 404."""
    form = get_owned_form(db, form_id, tutor_id)
    return templates.TemplateResponse(
        request,
        "lead/_form_dialog.html",
        form_dialog_context(_base_url(request), form=form),
    )
