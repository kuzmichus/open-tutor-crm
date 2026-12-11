"""Добавление ученика в черновик: мгновенное htmx-действие.

Ответ — готовый партиал списка (htmx подменяет контейнер `#draft-members`),
без кнопки «Сохранить» и без накопления в форме. Ошибка (в том числе
«Ученик уже в черновике») возвращает ту же панель с сообщением. Без JS —
303 на страницу черновика.

Чужой ученик не добавляется: 404, как у несуществующего. Успешный htmx-
ответ шлёт `schedule-changed`: интервалы добавленного участника пусты,
поэтому показанный результат подбора устарел и секция окон сбрасывается.
"""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.common.responses import is_htmx
from app.common.services.forms import text_value
from app.database import get_db
from app.scheduling.services.access import (
    get_owned_schedule_draft,
    require_tutor_id,
)
from app.scheduling.services.members import add_member
from app.scheduling.services.panel_context import members_panel_context
from app.student.services.access import get_owned_student
from app.templating import templates

router = APIRouter()


@router.post("/tutor/schedules/{draft_id}/members", response_class=HTMLResponse)
async def member_create(
    request: Request,
    draft_id: str,
    db: Session = Depends(get_db),
    tutor_id: str = Depends(require_tutor_id),
):
    """Добавляет ученика; успех — партиал списка, повтор — ошибка формы."""
    draft = get_owned_schedule_draft(db, draft_id, tutor_id)
    form = await request.form()
    student_id = text_value(form, "student_id")

    # Чужой (и несуществующий) ученик неотличим от отсутствующего: 404.
    if student_id:
        get_owned_student(db, student_id, tutor_id)
        _, errors = add_member(db, draft.id, student_id)
    else:
        errors = ["Выберите ученика."]

    context = members_panel_context(
        db,
        tutor_id,
        draft,
        error=errors[0] if errors else None,
    )
    if not is_htmx(request):
        return RedirectResponse(
            url=f"/tutor/schedules/{draft.id}", status_code=303
        )
    response = templates.TemplateResponse(
        request, "scheduling/_members.html", context
    )
    if not errors:
        # Состав — вход движка пересечения: новый участник обнуляет
        # показанный результат, секция окон сбрасывается в подсказку.
        response.headers["HX-Trigger"] = "schedule-changed"
    return response
