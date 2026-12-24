"""Форма создания ученика (модальное окно)."""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.lead.services.access import get_owned_lead
from app.lead.services.student_prefill import lead_prefill
from app.student.services.access import require_tutor_id
from app.student.services.form_context import form_context, new_student_form_context
from app.templating import templates

router = APIRouter()


@router.get("/tutor/students/new", response_class=HTMLResponse)
def new_student_form(
    request: Request,
    lead_id: str | None = None,
    db: Session = Depends(get_db),
    tutor_id: str = Depends(require_tutor_id),
) -> HTMLResponse:
    """Пустая форма создания для вставки в `#modal`.

    `?lead_id=` открывает ту же форму с предзаполненными из заявки полями
    и строкой контакта родителя; чужая и несуществующая заявка — 404.
    """
    form = new_student_form_context()["form"]
    rows = None
    linked_lead_id = ""
    if lead_id:
        lead = get_owned_lead(db, lead_id, tutor_id)
        form, rows = lead_prefill(lead)
        linked_lead_id = lead.id
    context = form_context(
        db,
        form,
        tutor_id=tutor_id,
        rows=rows,
        lead_id=linked_lead_id,
    )
    return templates.TemplateResponse(request, "student/_form.html", context)
