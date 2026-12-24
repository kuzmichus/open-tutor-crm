"""Карточка заявки в модальном окне (`GET /tutor/leads/{lead_id}`)."""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.lead.models.lead_form import LeadForm
from app.lead.services.access import get_owned_lead, require_tutor_id
from app.templating import templates
from app.tutor.models.tutor import Tutor

router = APIRouter()

LEADS_URL = "/tutor/leads"


def lead_card_context(db: Session, lead, tutor, *, saved: bool = False) -> dict:
    """Контекст шаблона карточки заявки."""
    form = db.get(LeadForm, lead.form_id)
    return {
        "lead": lead,
        "form": form,
        "form_name": form.name if form is not None else "",
        "tutor": tutor,
        "fields": lead.fields or [],
        "saved": saved,
    }


@router.get(f"{LEADS_URL}/{{lead_id}}", response_class=HTMLResponse)
def lead_card(
    lead_id: str,
    request: Request,
    db: Session = Depends(get_db),
    tutor_id: str = Depends(require_tutor_id),
) -> HTMLResponse:
    """Карточка заявки этого репетитора; чужая и отсутствующая — 404."""
    lead = get_owned_lead(db, lead_id, tutor_id)
    tutor = db.get(Tutor, tutor_id)
    return templates.TemplateResponse(
        request,
        "lead/_lead_card.html",
        lead_card_context(db, lead, tutor),
    )
