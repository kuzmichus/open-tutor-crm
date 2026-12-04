"""Удаление черновика расписания: состав и интервалы уходят каскадом.

Подтверждение — на клиенте (двухшаговое): второй клик по «Точно удалить?»
отправляет POST. Ответ — свежая сетка карточек (htmx) либо 303 на список
(без JS). При наличии учеников текст подтверждения дополнительно
предупреждает, что состав и интервалы удалятся.

Быстрое удаление пустого черновика приходит со скрытым `expect_empty=1`:
сервис заново проверяет состав в той же транзакции. Если в другой вкладке
его успели пополнить, удаление отменяется и ответ — 303 на карточку с
`?stale_delete=1` (guard стоит до ветки htmx: удаления не было, события
`schedule-deleted` быть не должно).

Чужой черновик отвечает как отсутствующий (404).
"""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.common.responses import is_htmx
from app.database import get_db
from app.scheduling.services.access import get_owned_schedule_draft, require_tutor_id
from app.scheduling.services.draft_writer import delete_draft
from app.scheduling.services.drafts import draft_options
from app.templating import templates

router = APIRouter()

LIST_URL = "/tutor/schedules"


@router.post("/tutor/schedules/{draft_id}/delete", response_class=HTMLResponse)
async def delete_draft_view(
    request: Request,
    draft_id: str,
    db: Session = Depends(get_db),
    tutor_id: str = Depends(require_tutor_id),
):
    """Удаляет черновик; чужой черновик отвечает как отсутствующий (404)."""
    draft = get_owned_schedule_draft(db, draft_id, tutor_id)

    # Guard срабатывает по наличию поля, а не по его значению: форму могла
    # отправить устаревшая вкладка. Проверка идёт до ветки htmx — при отказе
    # сетку вставлять нельзя, контейнера #schedules-grid на карточке нет.
    form = await request.form()
    require_empty = "expect_empty" in form
    errors = delete_draft(db, draft, require_empty=require_empty)
    if errors:
        return RedirectResponse(
            url=f"/tutor/schedules/{draft_id}?stale_delete=1",
            status_code=303,
        )

    if not is_htmx(request):
        return RedirectResponse(url=LIST_URL, status_code=303)

    options = draft_options(db, tutor_id)
    response = templates.TemplateResponse(
        request,
        "scheduling/_grid.html",
        {"options": options, "total": len(options)},
    )
    # Сетка уже пришла в ответе; модалка/страница черновика реагирует
    # событием (если открыта на отдельной странице — перезапрашивает список).
    response.headers["HX-Trigger"] = "schedule-deleted"
    return response