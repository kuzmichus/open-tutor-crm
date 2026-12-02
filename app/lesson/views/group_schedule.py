"""Вкладка «Расписание» группы — фрагмент модалки управления (TOCRM-86).

Панель приходит лениво: слот вкладки «Расписание» в `group/_manage.html`
запрашивает её с `hx-trigger="load, lesson-saved from:body"` — как
панель занятий, отдельным HTML-эндпоинтом, а не полями формы группы
(модалка — единая `<form>`, и всё, что попадает в неё, уходило бы в
POST).

Маршрут живёт в пространстве `/tutor/groups`, но по домену это уроки:
выборку делает `lesson.services.group_schedule` (активные серии и
ближайшее занятие), владелец группы проверяется ри-экспортом
`get_owned_group` — чужая группа и несуществующая неразличимы: 404.
"""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.lesson.services.access import get_owned_group, require_tutor_id
from app.lesson.services.group_schedule import get_group_schedule
from app.templating import templates
from app.tutor.models.tutor import Tutor

router = APIRouter()

@router.get(
    "/tutor/groups/{group_id}/schedule",
    response_class=HTMLResponse,
)
def group_schedule_panel(
    request: Request,
    group_id: str,
    db: Session = Depends(get_db),
    tutor_id: str = Depends(require_tutor_id),
) -> HTMLResponse:
    """Расписание группы; чужая и несуществующая группы — 404."""
    group = get_owned_group(db, group_id, tutor_id)
    tutor = db.get(Tutor, tutor_id)
    schedule = get_group_schedule(db, group, tutor)
    return templates.TemplateResponse(
        request,
        "lesson/_group_schedule.html",
        {
            "group": group,
            "tutor": tutor,
            "series": schedule.series,
            "next_lesson": schedule.next_lesson,
        },
    )
