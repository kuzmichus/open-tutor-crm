"""Модалка смены слага курсового лендинга (`GET /tutor/landing/rename`).

Ответ — фрагмент формы для вставки в `#modal`: только поле нового слага,
предзаполненное текущим. Название лендинга не меняется и полем не
редактируется. Текущий слаг передаётся в `action` формы, чтобы запрос
попал в тот же лендинг; новый слаг — отдельным полем `new_slug`, иначе
он конфликтовал бы с query-параметром `slug`.
"""

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse

from app.common.access import require_tutor_id
from app.landing.services.access import landing_enabled, resolve_course_landing
from app.templating import templates

router = APIRouter()

RENAME_LANDING_URL = "/tutor/landing/rename"


def form_context(
    *,
    slug: str,
    new_slug: str,
    title: str,
    errors: list[str] | None = None,
) -> dict:
    """Контекст фрагмента формы смены слага для GET и повторной отрисовки POST."""
    return {
        "slug": slug,
        "title": title,
        "new_slug": new_slug,
        "errors": errors or [],
        "action": f"{RENAME_LANDING_URL}?slug={slug}",
    }


@router.get(RENAME_LANDING_URL, response_class=HTMLResponse)
def rename_landing_form(
    request: Request,
    slug: str = "",
    tutor_id: str = Depends(require_tutor_id),
) -> HTMLResponse:
    """Форма смены слага для курсового лендинга; главный — 404."""
    if not landing_enabled():
        raise HTTPException(status_code=404)
    storage, meta = resolve_course_landing(slug)
    return templates.TemplateResponse(
        request,
        "landing/_rename_landing.html",
        form_context(
            slug=storage.slug,
            new_slug=storage.slug,
            title=meta.title,
        ),
    )