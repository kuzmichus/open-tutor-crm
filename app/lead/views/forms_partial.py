"""Партиал таблицы форм для htmx (`GET /tutor/leads/forms`)."""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.lead.services.access import LoginRequired, require_tutor_id
from app.lead.services.forms_list import forms_with_links, tutor_forms
from app.templating import templates
from app.tutor.models.tutor import Tutor

router = APIRouter()


@router.get("/tutor/leads/forms", response_class=HTMLResponse)
def forms_partial(
    request: Request,
    db: Session = Depends(get_db),
    tutor_id: str = Depends(require_tutor_id),
) -> HTMLResponse:
    """Таблица форм репетитора со ссылками и iframe-кодом."""
    tutor = db.get(Tutor, tutor_id)
    if tutor is None:
        raise LoginRequired()
    return templates.TemplateResponse(
        request,
        "lead/_forms.html",
        {
            "forms": forms_with_links(
                tutor_forms(db, tutor_id), str(request.base_url)
            ),
        },
    )
