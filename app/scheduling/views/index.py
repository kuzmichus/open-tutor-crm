"""Список черновиков расписания: страница с сеткой карточек.

`tutor_id` приходит только из сессии (`require_tutor_id`), поэтому в
выборку не попадают черновики других репетиторов.
"""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.scheduling.services.access import require_tutor_id
from app.scheduling.services.drafts import draft_options
from app.scheduling.services.page_context import page_context
from app.templating import templates

router = APIRouter()


@router.get("/tutor/schedules", response_class=HTMLResponse)
def schedules_index(
    request: Request,
    db: Session = Depends(get_db),
    tutor_id: str = Depends(require_tutor_id),
) -> HTMLResponse:
    """Страница «Составление расписания» вошедшего репетитора."""
    options = draft_options(db, tutor_id)

    return templates.TemplateResponse(
        request,
        "scheduling/index.html",
        page_context(db, tutor_id, options=options, total=len(options)),
    )
