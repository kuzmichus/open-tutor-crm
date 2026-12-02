"""Удаление интервала черновика: мгновенное htmx-действие.

Редактирования интервала нет — изменить = удалить и добавить. Ответ —
партиал списка; без JS — 303 на страницу черновика. Чужая строка
интервала отвечает как отсутствующая (404).

Успешный htmx-ответ шлёт событие `schedule-changed`: интервалы — вход
движка подбора, поэтому секция «Предложенные окна» возвращается в
начальную подсказку вместо устаревшего результата.
"""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.common.responses import is_htmx
from app.database import get_db
from app.scheduling.services.access import (
    get_owned_interval,
    get_owned_schedule_draft,
    require_tutor_id,
)
from app.scheduling.services.drafts import list_intervals
from app.scheduling.services.intervals import delete_interval
from app.scheduling.services.panel_context import intervals_panel_context
from app.templating import templates

router = APIRouter()


@router.post(
    "/tutor/schedules/{draft_id}/intervals/{interval_id}/delete",
    response_class=HTMLResponse,
)
def interval_delete(
    request: Request,
    draft_id: str,
    interval_id: str,
    db: Session = Depends(get_db),
    tutor_id: str = Depends(require_tutor_id),
):
    """Удаляет интервал черновика; чужая строка — 404."""
    draft = get_owned_schedule_draft(db, draft_id, tutor_id)
    interval = get_owned_interval(db, draft, interval_id)
    delete_interval(db, interval)

    if not is_htmx(request):
        return RedirectResponse(
            url=f"/tutor/schedules/{draft.id}", status_code=303
        )
    response = templates.TemplateResponse(
        request,
        "scheduling/_intervals.html",
        intervals_panel_context(draft, intervals=list_intervals(db, draft.id)),
    )
    response.headers["HX-Trigger"] = "schedule-changed"
    return response
