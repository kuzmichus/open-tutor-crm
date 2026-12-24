"""Действия в карточке заявки: комментарий и смена статуса.

Оба действия работают через htmx: возвращают обновлённую карточку в `#modal`
и шлют `HX-Trigger: lead-saved`, чтобы список и счётчик сайдбара
перечитались с сервера. Без `HX-Request` — обычный 303 на страницу заявок.
"""

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.common.responses import is_htmx
from app.common.services.forms import text_value
from app.database import get_db
from app.lead.services.access import get_owned_lead, require_tutor_id
from app.lead.services.lead_writer import change_status, save_comment
from app.lead.views.lead_card import lead_card_context
from app.templating import templates
from app.tutor.models.tutor import Tutor

router = APIRouter()

LEADS_URL = "/tutor/leads"

_ACTIONS = {
    "mark_processed": "processed",
    "processed": "processed",
    "mark_new": "new",
    "new": "new",
}


def _card_response(request, db, lead, tutor, *, saved=False) -> HTMLResponse:
    """Обновлённая карточка с событием для списка и счётчика."""
    response = templates.TemplateResponse(
        request,
        "lead/_lead_card.html",
        lead_card_context(db, lead, tutor, saved=saved),
    )
    response.headers["HX-Trigger"] = "lead-saved"
    return response


@router.post(f"{LEADS_URL}/{{lead_id}}/comment", response_class=HTMLResponse)
async def save_lead_comment(
    lead_id: str,
    request: Request,
    db: Session = Depends(get_db),
    tutor_id: str = Depends(require_tutor_id),
) -> HTMLResponse:
    """Сохраняет внутренний комментарий; карточка остаётся открытой."""
    lead = get_owned_lead(db, lead_id, tutor_id)
    form = await request.form()
    save_comment(db, lead, text_value(form, "comment"))
    if not is_htmx(request):
        return RedirectResponse(url=LEADS_URL, status_code=303)
    tutor = db.get(Tutor, tutor_id)
    return _card_response(request, db, lead, tutor, saved=True)


@router.post(f"{LEADS_URL}/{{lead_id}}/status", response_class=HTMLResponse)
async def change_lead_status(
    lead_id: str,
    request: Request,
    db: Session = Depends(get_db),
    tutor_id: str = Depends(require_tutor_id),
) -> HTMLResponse:
    """Меняет статус заявки и обновляет карточку/список через htmx."""
    lead = get_owned_lead(db, lead_id, tutor_id)
    form = await request.form()
    action = text_value(form, "action") or text_value(form, "status")
    new_status = _ACTIONS.get(action)
    if new_status is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST)
    change_status(db, lead, new_status)
    if not is_htmx(request):
        return RedirectResponse(url=LEADS_URL, status_code=303)
    tutor = db.get(Tutor, tutor_id)
    return _card_response(request, db, lead, tutor)
