"""Партиал таблицы заявок для htmx (`GET /tutor/leads/list`)."""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.lead.services.access import require_tutor_id
from app.lead.services.leads_list import normalize_status, tutor_leads
from app.templating import templates

router = APIRouter()

LEADS_URL = "/tutor/leads"


@router.get(f"{LEADS_URL}/list", response_class=HTMLResponse)
def leads_list_partial(
    request: Request,
    db: Session = Depends(get_db),
    tutor_id: str = Depends(require_tutor_id),
) -> HTMLResponse:
    """Таблица заявок выбранного статуса фрагментом для вкладки."""
    status = normalize_status(request.query_params.get("status"))
    return templates.TemplateResponse(
        request,
        "lead/_leads.html",
        {
            "status": status,
            "leads": tutor_leads(db, tutor_id, status),
        },
    )
