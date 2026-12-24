"""Создание ученика: обработка формы и возврат карточки в сетку."""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.common.responses import is_htmx
from app.common.services.forms import text_value
from app.database import get_db
from app.lead.services.access import get_owned_lead
from app.lead.services.lead_writer import attach_student
from app.student.services.access import require_tutor_id
from app.student.services.form_context import form_context
from app.student.services.list_metrics import attach_card_metrics
from app.student.services.presentation import form_from_data
from app.student.services.student_form import (
    parse_contact_rows,
    parse_student_form,
    validate_contacts,
)
from app.student.services.student_writer import create_student
from app.student.services.students import build_cards
from app.templating import templates
from app.tutor.models.tutor import Tutor
from app.tutor.services.clock import as_utc, utcnow

router = APIRouter()


@router.post("/tutor/students", response_class=HTMLResponse)
async def create_student_view(
    request: Request,
    db: Session = Depends(get_db),
    tutor_id: str = Depends(require_tutor_id),
):
    """Создаёт ученика; `tutor_id` берётся только из сессии.

    `tutor_id`, переданный в форме, игнорируется: владелец всегда вошедший
    репетитор. Успех — карточка ученика для вставки в сетку, ошибка — та же
    форма с сообщением. При `lead_id` сначала проверяется владение заявкой;
    предварительная проверка связи — быстрый путь, а окончательно дубль
    отсекает атомарный `attach_student` в той же транзакции, что и создание
    ученика, поэтому параллельные сохранения не создают двух учеников.
    """
    form = await request.form()
    data, errors = parse_student_form(form)
    rows = parse_contact_rows(form)
    errors = errors + validate_contacts(rows)

    lead_id = text_value(form, "lead_id")
    lead = None
    if lead_id:
        lead = get_owned_lead(db, lead_id, tutor_id)
        if lead.student_id:
            errors = errors + ["Ученик по этой заявке уже создан."]

    if errors:
        return _form_response(
            request,
            db,
            tutor_id,
            data,
            errors,
            rows,
            lead_id=lead_id,
        )

    # При заявке коммит откладывается до атомарной привязки: ученик,
    # контакты и связь сохраняются одной транзакцией.
    student, save_errors = create_student(
        db, tutor_id, data, rows, commit=lead is None
    )
    if save_errors:
        return _form_response(
            request,
            db,
            tutor_id,
            data,
            save_errors,
            rows,
            lead_id=lead_id,
        )

    if lead is not None:
        if not attach_student(db, lead.id, student.id):
            db.rollback()
            return _form_response(
                request,
                db,
                tutor_id,
                data,
                ["Ученик по этой заявке уже создан."],
                rows,
                lead_id=lead_id,
            )
        db.commit()
        target = f"/tutor/students/{student.id}"
        if not is_htmx(request):
            return RedirectResponse(url=target, status_code=303)
        response = HTMLResponse(content="", status_code=200)
        response.headers["HX-Redirect"] = target
        response.headers["HX-Trigger"] = "lead-saved"
        return response

    if not is_htmx(request):
        return RedirectResponse(url="/tutor/students", status_code=303)

    card = attach_card_metrics(
        db, build_cards(db, [student])[0], now=as_utc(utcnow())
    )
    response = templates.TemplateResponse(
        request, "student/_card.html", {"card": card, "tutor": db.get(Tutor, tutor_id)}
    )
    # Карточка встаёт в начало сетки, модалка закрывается по событию.
    response.headers["HX-Retarget"] = "#students-grid"
    response.headers["HX-Reswap"] = "afterbegin"
    response.headers["HX-Trigger"] = "student-saved"
    return response


def _form_response(
    request,
    db,
    tutor_id,
    data,
    errors,
    rows,
    *,
    lead_id: str,
) -> HTMLResponse:
    """Повторный показ формы ученика с ошибками и сохранённым `lead_id`."""
    context = form_context(
        db,
        form_from_data(data),
        tutor_id=tutor_id,
        errors=errors,
        rows=rows,
        lead_id=lead_id,
    )
    return templates.TemplateResponse(request, "student/_form.html", context)
