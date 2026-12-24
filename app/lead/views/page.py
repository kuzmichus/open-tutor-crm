"""Страница «Заявки»: вкладки «Заявки» и «Формы» (спека lead-management).

`GET /tutor/leads?tab=leads|forms&status=new|processed`. Активная вкладка
хранится в URL-параметре; неизвестное значение сводится к «Заявки».
"""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.lead.services.access import LoginRequired, require_tutor_id
from app.lead.services.forms_list import forms_with_links, tutor_forms
from app.lead.services.leads_list import normalize_status, tutor_leads
from app.templating import templates
from app.tutor.models.tutor import Tutor

router = APIRouter()

LEADS_URL = "/tutor/leads"
TABS = ("leads", "forms")


def normalize_tab(value: str | None) -> str:
    """Вкладка из адреса; неизвестная или пустая — «Заявки»."""
    return value if value in TABS else "leads"


@router.get(LEADS_URL, response_class=HTMLResponse)
def leads_page(
    request: Request,
    db: Session = Depends(get_db),
    tutor_id: str = Depends(require_tutor_id),
) -> HTMLResponse:
    """Страница заявок и форм вошедшего репетитора."""
    tutor = db.get(Tutor, tutor_id)
    if tutor is None:
        raise LoginRequired()

    tab = normalize_tab(request.query_params.get("tab"))
    status = normalize_status(request.query_params.get("status"))
    base_url = str(request.base_url)

    return templates.TemplateResponse(
        request,
        "lead/index.html",
        {
            "active_page": "leads",
            "user_name": tutor.name,
            "user_role": "Владелец",
            "tutor": tutor,
            "tab": tab,
            "status": status,
            "leads": tutor_leads(db, tutor_id, status) if tab == "leads" else [],
            "forms": (
                forms_with_links(tutor_forms(db, tutor_id), base_url)
                if tab == "forms"
                else []
            ),
        },
    )
