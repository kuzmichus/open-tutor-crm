"""Добавление интервала участнику черновика: мгновенное htmx-действие.

Ввод — `<input type="time">` и селект дня недели; успех возвращает
вложенный блок интервалов этого участника, ошибка (точный дубль, конец
не позже начала, интервал через полночь) — тот же блок с формой строки
и сообщением. Без JS — 303 на страницу черновика.

Успешный htmx-ответ дополнительно шлёт событие `schedule-changed`:
секция «Предложенные окна» могла показывать результат, а интервалы —
вход движка, поэтому секция сбрасывается в подсказку. Ошибка события не
шлёт: список интервалов не изменился.
"""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.common.responses import is_htmx
from app.common.services.forms import text_value
from app.database import get_db
from app.scheduling.services.access import (
    get_owned_member,
    get_owned_schedule_draft,
    require_tutor_id,
)
from app.scheduling.services.drafts import list_member_intervals
from app.scheduling.services.intervals import add_interval, parse_interval_form
from app.scheduling.services.panel_context import member_intervals_context
from app.templating import templates

router = APIRouter()


def _form_from_raw(form) -> dict:
    """Значения строки интервала для повторной отрисовки после ошибки."""
    return {
        "weekday": text_value(form, "weekday"),
        "start": text_value(form, "start"),
        "end": text_value(form, "end"),
    }


@router.post(
    "/tutor/schedules/{draft_id}/members/{member_id}/intervals",
    response_class=HTMLResponse,
)
async def interval_create(
    request: Request,
    draft_id: str,
    member_id: str,
    db: Session = Depends(get_db),
    tutor_id: str = Depends(require_tutor_id),
):
    """Добавляет интервал участнику; успех — партиал, ошибка — форма."""
    draft = get_owned_schedule_draft(db, draft_id, tutor_id)
    get_owned_member(db, draft, member_id)
    form = await request.form()
    data, errors = parse_interval_form(form)

    if not errors:
        _, errors = add_interval(db, member_id, data)

    intervals = list_member_intervals(db, member_id)
    if not is_htmx(request):
        return RedirectResponse(
            url=f"/tutor/schedules/{draft.id}", status_code=303
        )
    response = templates.TemplateResponse(
        request,
        "scheduling/_intervals.html",
        member_intervals_context(
            draft,
            member_id,
            intervals=intervals,
            form=_form_from_raw(form) if errors else None,
            errors=errors,
        ),
    )
    if not errors:
        response.headers["HX-Trigger"] = "schedule-changed"
    return response
