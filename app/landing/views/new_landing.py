"""Модалка создания курсового лендинга (`GET /tutor/landing/new`).

Ответ — фрагмент формы для вставки в `#modal`: название, слаг с
неизменяемым префиксом адреса и селект шаблонов из закрытого реестра.
Полей контента нет: черновик рендерится выбранным шаблоном на сервере.
Адрес страницы при открытии формы не меняется (htmx-запрос в модалку).
"""

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse

from app.common.access import require_tutor_id
from app.landing.services.access import landing_enabled
from app.landing.services.template_registry import (
    DEFAULT_CREATE_TEMPLATE_ID,
    template_choices,
)
from app.templating import templates

router = APIRouter()

NEW_LANDING_URL = "/tutor/landing/new"
CREATE_LANDING_URL = "/tutor/landing"


def form_context(
    *,
    title: str = "",
    slug: str = "",
    template: str = DEFAULT_CREATE_TEMPLATE_ID,
    errors: list[str] | None = None,
) -> dict:
    """Контекст фрагмента формы создания для GET и повторной отрисовки POST."""
    return {
        "form": {"title": title, "slug": slug, "template": template},
        "template_options": template_choices(),
        "errors": errors or [],
        "action": CREATE_LANDING_URL,
    }


@router.get(NEW_LANDING_URL, response_class=HTMLResponse)
def new_landing_form(
    request: Request,
    tutor_id: str = Depends(require_tutor_id),
) -> HTMLResponse:
    """Пустая форма создания для вставки в контейнер `#modal`."""
    if not landing_enabled():
        raise HTTPException(status_code=404)
    return templates.TemplateResponse(
        request,
        "landing/_new_landing.html",
        form_context(),
    )
