"""Создание черновика расписания: форма и обновление списка.

Успех закрывает модалку и поднимает событие `schedule-saved`: сетка
`#schedules-grid` перезапрашивает партиал `/tutor/schedules/list`,
поэтому страница не перезагружается. Без JS (нет `HX-Request`) —
303-редирект на список (см. `saved_response`).

Ошибка отдаёт ту же форму: htmx получает фрагмент для `#modal`, запрос
без JS — полноценную страницу формы с сообщениями.
"""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.common.responses import is_htmx, saved_response
from app.database import get_db
from app.scheduling.services.access import require_tutor_id
from app.scheduling.services.draft_form import form_from_data, parse_draft_form
from app.scheduling.services.draft_writer import create_draft
from app.scheduling.services.page_context import page_context
from app.scheduling.services.panel_context import (
    NEW_DRAFT_SUBTITLE,
    NEW_DRAFT_TITLE,
    draft_form_context,
)
from app.templating import templates

router = APIRouter()

LIST_URL = "/tutor/schedules"


def _form_response(
    request: Request,
    db: Session,
    tutor_id: str,
    data: dict,
    errors: list[str],
) -> HTMLResponse:
    """Повторная отрисовка формы с ошибками и введёнными значениями."""
    context = draft_form_context(
        db,
        tutor_id,
        form=form_from_data(data),
        action="/tutor/schedules",
        title=NEW_DRAFT_TITLE,
        subtitle=NEW_DRAFT_SUBTITLE,
        errors=errors,
        cancel_url=LIST_URL,
    )
    if is_htmx(request):
        return templates.TemplateResponse(
            request, "scheduling/_draft_form.html", context
        )
    # Страница без JS: форма на месте модалки, «Отмена» — ссылка.
    return templates.TemplateResponse(
        request,
        "scheduling/form_page.html",
        page_context(db, tutor_id, standalone=True, **context),
    )


@router.post("/tutor/schedules", response_class=HTMLResponse)
async def create_draft_view(
    request: Request,
    db: Session = Depends(get_db),
    tutor_id: str = Depends(require_tutor_id),
):
    """Создаёт черновик; `tutor_id` берётся только из сессии."""
    form = await request.form()
    data, errors = parse_draft_form(form)

    if not errors:
        _, errors = create_draft(db, tutor_id, data)

    if errors:
        return _form_response(request, db, tutor_id, data, errors)

    # Пустой ответ очищает `#modal`, событие перезапрашивает сетку.
    return saved_response(request, "schedule-saved", LIST_URL)