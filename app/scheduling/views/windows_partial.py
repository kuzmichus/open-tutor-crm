"""Партиал секции «Предложенные окна» черновика.

Отдаёт контекст `plan_view.windows_context`: без `run` — начальную
подсказку, с `run=1` — результат подбора. Один шаблон используется и
полной страницей с `?run=1`, поэтому состояние не разъезжается между
путями с JS и без JS. Чужой черновик отвечает как отсутствующий (404).
"""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.scheduling.services.access import get_owned_schedule_draft, require_tutor_id
from app.scheduling.services.plan_view import windows_context
from app.templating import templates

router = APIRouter()


@router.get(
    "/tutor/schedules/{draft_id}/windows", response_class=HTMLResponse
)
def windows_partial(
    request: Request,
    draft_id: str,
    run: str = "",
    split_error: str = "",
    done: str = "",
    db: Session = Depends(get_db),
    tutor_id: str = Depends(require_tutor_id),
) -> HTMLResponse:
    """Партиал предложенных окон; чужой черновик — 404."""
    draft = get_owned_schedule_draft(db, draft_id, tutor_id)
    return templates.TemplateResponse(
        request,
        "scheduling/_windows.html",
        windows_context(
            db,
            draft,
            run=run == "1",
            split_error=split_error,
            done=done == "1",
        ),
    )
