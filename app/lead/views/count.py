"""Счётчик новых заявок для пункта сайдбара (`GET /tutor/leads/count`)."""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.lead.services.access import require_tutor_id
from app.lead.services.leads_list import new_leads_count

router = APIRouter()


@router.get("/tutor/leads/count", response_class=HTMLResponse)
def leads_count_partial(
    request: Request,
    db: Session = Depends(get_db),
    tutor_id: str = Depends(require_tutor_id),
) -> HTMLResponse:
    """Число необработанных заявок; ноль — пустое тело."""
    count = new_leads_count(db, tutor_id)
    return HTMLResponse(content=str(count) if count else "")
