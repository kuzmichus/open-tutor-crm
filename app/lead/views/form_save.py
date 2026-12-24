"""Сохранение формы заявки: создание и обновление.

Ошибки возвращают диалог с введёнными значениями. Обновление закрывает
диалог событием `lead-form-closed` и поднимает `lead-saved` для таблицы
форм и счётчика сайдбара; создание остаётся в диалоге, но уже с id и
ссылкой/iframe, и тоже обновляет таблицу.
"""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.common.responses import is_htmx
from app.common.services.forms import text_value
from app.database import get_db
from app.lead.services.access import (
    LoginRequired,
    get_owned_form,
    require_tutor_id,
)
from app.lead.services.fields import parse_fields_form
from app.lead.services.form_dialog import form_dialog_context
from app.lead.services.form_writer import create_form, update_form
from app.templating import templates
from app.tutor.models.tutor import Tutor

router = APIRouter()

FORMS_URL = "/tutor/leads?tab=forms"


def _base_url(request: Request) -> str:
    """Адрес origin текущего запроса для абсолютной ссылки формы."""
    return str(request.base_url)


def _dialog(
    request: Request,
    *,
    form=None,
    fields: list[dict] | None = None,
    name: str | None = None,
    errors: list[str] | None = None,
) -> HTMLResponse:
    """Ответ с диалогом формы."""
    return templates.TemplateResponse(
        request,
        "lead/_form_dialog.html",
        form_dialog_context(
            _base_url(request),
            form=form,
            fields=fields,
            name=name,
            errors=errors,
        ),
    )


@router.post("/tutor/leads/forms", response_class=HTMLResponse)
async def create_form_view(
    request: Request,
    db: Session = Depends(get_db),
    tutor_id: str = Depends(require_tutor_id),
) -> HTMLResponse:
    """Создаёт форму; после успеха возвращает диалог правки со ссылкой."""
    tutor = db.get(Tutor, tutor_id)
    if tutor is None:
        raise LoginRequired()

    form_data = await request.form()
    name = text_value(form_data, "name")
    fields = parse_fields_form(form_data)
    created, errors = create_form(db, tutor_id, name, fields)
    if errors:
        return _dialog(request, fields=fields, name=name, errors=errors)

    if not is_htmx(request):
        return RedirectResponse(url=FORMS_URL, status_code=303)

    response = _dialog(request, form=created)
    response.headers["HX-Trigger"] = "lead-saved"
    return response


@router.post("/tutor/leads/forms/{form_id}", response_class=HTMLResponse)
async def update_form_view(
    form_id: str,
    request: Request,
    db: Session = Depends(get_db),
    tutor_id: str = Depends(require_tutor_id),
) -> HTMLResponse:
    """Обновляет свою форму; чужая и несуществующая — 404."""
    form = get_owned_form(db, form_id, tutor_id)
    form_data = await request.form()
    name = text_value(form_data, "name")
    fields = parse_fields_form(form_data)
    _, errors = update_form(db, form, name, fields)
    if errors:
        return _dialog(request, form=form, fields=fields, name=name, errors=errors)

    if not is_htmx(request):
        return RedirectResponse(url=FORMS_URL, status_code=303)

    return HTMLResponse(
        content="",
        headers={
            "HX-Trigger": "lead-saved, lead-form-closed",
            "HX-Reswap": "none",
        },
    )
