"""Партиал сетки черновиков для htmx (после создания и удаления).

Отдаёт только карточки или пустое состояние — без страницы и сайдбара,
чтобы ответ можно было вставить в `#schedules-grid`.
"""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.scheduling.services.access import require_tutor_id
from app.scheduling.services.drafts import draft_options
from app.templating import templates

router = APIRouter()


@router.get("/tutor/schedules/list", response_class=HTMLResponse)
def schedules_list_partial(
    request: Request,
    db: Session = Depends(get_db),
    tutor_id: str = Depends(require_tutor_id),
) -> HTMLResponse:
    """Сетка карточек черновиков вошедшего репетитора."""
    options = draft_options(db, tutor_id)

    return templates.TemplateResponse(
        request,
        "scheduling/_grid.html",
        {"options": options, "total": len(options)},
    )
