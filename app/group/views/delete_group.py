"""Удаление группы: членство уходит каскадом, ученики остаются.

Подтверждение — на клиенте (двухшаговое, решение D7): второй клик по
«Точно удалить?» отправляет POST. Ответ — свежая сетка карточек, поэтому
страница не перезагружается, а модалка закрывается событием.

Уроки группы уходят каскадом вместе с ней, а вместе с уроками — строки
`calendar_events`. Поэтому события в Google удаляются **до** удаления
группы: после каскада их id уже не узнать, и события остались бы в
календаре навсегда (design D7). Файлы ДЗ уроков удаляются там же до
каскада — метаданные `files` и объекты хранилища каскад не трогает.
"""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.common.access import require_tutor_id
from app.common.responses import is_htmx
from app.database import get_db
from app.files.services.removal import delete_homework_files
from app.gcalendar.services.sync import delete_lesson_event
from app.group.services.access import get_owned_group
from app.group.services.group_writer import delete_group
from app.group.services.groups import group_options
from app.lesson.models.lesson import Lesson
from app.templating import templates
from app.tutor.models.tutor import Tutor

router = APIRouter()

@router.post("/tutor/groups/{group_id}/delete", response_class=HTMLResponse)
def delete_group_view(
    request: Request,
    group_id: str,
    db: Session = Depends(get_db),
    tutor_id: str = Depends(require_tutor_id),
):
    """Удаляет группу; чужая группа отвечает как отсутствующая (404)."""
    group = get_owned_group(db, group_id, tutor_id)
    tutor = db.get(Tutor, tutor_id)

    # Уроки группы собираются до удаления: каскад снесёт и их, и строки
    # соответствий — события в Google надо удалить первыми (design D7).
    lessons = _group_lessons(db, group_id)
    for lesson in lessons:
        delete_lesson_event(db, tutor, lesson)

    # Файлы ДЗ уроков группы удаляются до каскада: каскад снимает строки
    # ДЗ и связки, но не метаданные `files` и не объекты хранилища — без
    # явного удаления они остались бы навсегда (аудит run-1, low). Тот же
    # порядок, что у одиночного урока и серии (lesson_remover).
    delete_homework_files(db, [lesson.id for lesson in lessons])

    delete_group(db, group)

    if not is_htmx(request):
        return RedirectResponse(url="/tutor/groups", status_code=303)

    options = group_options(db, tutor_id)
    response = templates.TemplateResponse(
        request,
        "group/_grid.html",
        {"options": options, "total": len(options)},
    )
    # Сетка уже пришла в ответе; модалка управления закрывается событием.
    response.headers["HX-Trigger"] = "group-deleted"
    return response

def _group_lessons(db: Session, group_id: str) -> list[Lesson]:
    """Уроки группы — по одной выборке, до каскадного удаления."""
    return list(
        db.scalars(select(Lesson).where(Lesson.group_id == group_id)).all()
    )
