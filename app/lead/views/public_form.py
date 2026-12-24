"""Публичная форма заявки (`/f/<form_id>`) и приём отправки.

Единственные маршруты модуля без сессии. Неизвестный id формы — 404.
Видимые поля и их подписи читаются из текущей конфигурации формы;
комментарий репетитора в публичной форме отсутствует. При ошибке
валидации значения сохраняются, а лимит попыток не расходуется.
"""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.lead.models.lead_form import LeadForm
from app.lead.services.fields import (
    normalize_fields,
    parse_submission,
    snapshot_fields,
    submission_values,
    visible_fields,
)
from app.lead.services.lead_writer import create_lead
from app.lead.services.rate_limit import (
    RATE_LIMITED_MESSAGE,
    client_fingerprint,
    is_rate_limited,
    register_attempt,
)
from app.templating import templates
from app.tutor.models.tutor import Tutor
from app.tutor.services.clock import utcnow

router = APIRouter()


def _form_or_404(db: Session, form_id: str) -> LeadForm:
    """Форма по публичному id; неизвестный id — 404."""
    form = db.get(LeadForm, form_id)
    if form is None:
        from fastapi import HTTPException, status

        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    return form


def _page(
    request: Request,
    db: Session,
    form: LeadForm,
    *,
    values: dict[str, str] | None = None,
    errors: list[str] | None = None,
    success: bool = False,
) -> HTMLResponse:
    """Страница публичной формы или экран успеха."""
    tutor = db.get(Tutor, form.tutor_id)
    fields = normalize_fields(form.fields)
    return templates.TemplateResponse(
        request,
        "lead/public.html",
        {
            "lead_form": form,
            "lead_tutor": tutor,
            "fields": visible_fields(fields),
            "values": values or submission_values(fields, {}),
            "errors": errors or [],
            "success": success,
            "action": f"/f/{form.id}/submit",
        },
    )


@router.get("/f/{form_id}", response_class=HTMLResponse)
def public_form_page(
    form_id: str,
    request: Request,
    db: Session = Depends(get_db),
) -> HTMLResponse:
    """Публичная форма без сессии и сайдбара."""
    form = _form_or_404(db, form_id)
    return _page(request, db, form)


@router.post("/f/{form_id}/submit", response_class=HTMLResponse)
async def submit_public_form(
    form_id: str,
    request: Request,
    db: Session = Depends(get_db),
) -> HTMLResponse:
    """Принимает заявку: валидация, лимит, снимок полей, экран успеха."""
    form = _form_or_404(db, form_id)
    form_data = await request.form()
    fields_config = normalize_fields(form.fields)
    values, errors = parse_submission(fields_config, form_data)
    if errors:
        return _page(
            request,
            db,
            form,
            values=submission_values(fields_config, form_data),
            errors=errors,
        )

    fingerprint = client_fingerprint(request)
    now = utcnow()
    if is_rate_limited(db, form.id, fingerprint, now=now):
        return _page(
            request,
            db,
            form,
            values=submission_values(fields_config, form_data),
            errors=[RATE_LIMITED_MESSAGE],
        )

    snapshot = snapshot_fields(fields_config, values or {})
    create_lead(db, form.id, snapshot)
    register_attempt(db, form.id, fingerprint, now=now)
    return _page(request, db, form, success=True)
