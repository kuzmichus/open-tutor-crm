"""Удаление ученика из черновика: мгновенное htmx-действие.

Членство удаляется, сама запись ученика не затрагивается, его интервалы
уезжают каскадом вместе со строкой участника. Ответ — партиал списка;
без JS — 303 на страницу черновика. Чужая строка участника отвечает как
отсутствующая (404). Успешный htmx-ответ шлёт `schedule-changed`:
доступность черновика изменилась, секция окон сбрасывается в подсказку.
"""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.common.responses import is_htmx
from app.database import get_db
from app.scheduling.services.access import (
    get_owned_member,
    get_owned_schedule_draft,
    require_tutor_id,
)
from app.scheduling.services.members import delete_member
from app.scheduling.services.panel_context import members_panel_context
from app.templating import templates

router = APIRouter()


@router.post(
    "/tutor/schedules/{draft_id}/members/{member_id}/delete",
    response_class=HTMLResponse,
)
def member_delete(
    request: Request,
    draft_id: str,
    member_id: str,
    db: Session = Depends(get_db),
    tutor_id: str = Depends(require_tutor_id),
):
    """Убирает ученика из черновика; чужая строка — 404."""
    draft = get_owned_schedule_draft(db, draft_id, tutor_id)
    member = get_owned_member(db, draft, member_id)
    delete_member(db, member)

    if not is_htmx(request):
        return RedirectResponse(
            url=f"/tutor/schedules/{draft.id}", status_code=303
        )
    response = templates.TemplateResponse(
        request,
        "scheduling/_members.html",
        members_panel_context(db, tutor_id, draft),
    )
    # Состав — вход движка пересечения: ушедший участник меняет
    # результат, секция окон сбрасывается в подсказку.
    response.headers["HX-Trigger"] = "schedule-changed"
    return response
