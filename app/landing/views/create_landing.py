"""Создание курсового лендинга из формы (`POST /tutor/landing`).

Порядок: проверка формы (название, слаг, занятость, id шаблона), затем
рендер черновика выбранным шаблоном в строку, затем запись каталога, меты
и `draft.html` через `create_landing`. Ошибка рендера случается до записи
и не оставляет на диске ни каталога, ни меты.

При ошибке валидации модалка не закрывается: ответ — HTTP 200 с тем же
фрагментом формы, текстом ошибки и введёнными значениями. Успех для
htmx — `HX-Redirect` на список, для обычной формы — 303 на тот же адрес
с `?status=created&slug=<slug>`.
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.common.access import LoginRequired, require_tutor_id
from app.common.responses import is_htmx
from app.database import get_db
from app.landing.services.access import landing_enabled
from app.landing.services.slug import validate_slug, validate_title
from app.landing.services.storage import (
    ERROR_SLUG_TAKEN,
    create_landing,
    is_slug_taken,
)
from app.landing.services.template_registry import (
    ERROR_TEMPLATE_UNKNOWN,
    is_available_template,
    render_template_draft,
)
from app.landing.views.new_landing import (
    CREATE_LANDING_URL,
    form_context,
)
from app.templating import templates
from app.tutor.models.tutor import Tutor

logger = logging.getLogger("landing")

router = APIRouter()


def _form_response(
    request: Request,
    *,
    title: str,
    slug: str,
    template: str,
    errors: list[str],
) -> HTMLResponse:
    """Повторная отрисовка модалки с ошибками и введёнными значениями."""
    return templates.TemplateResponse(
        request,
        "landing/_new_landing.html",
        form_context(
            title=title,
            slug=slug,
            template=template,
            errors=errors,
        ),
    )


@router.post(CREATE_LANDING_URL, response_class=HTMLResponse)
async def create_landing_view(
    request: Request,
    db: Session = Depends(get_db),
    tutor_id: str = Depends(require_tutor_id),
):
    """Создаёт курсовой лендинг; `tutor_id` берётся только из сессии."""
    if not landing_enabled():
        raise HTTPException(status_code=404)
    if db.get(Tutor, tutor_id) is None:
        raise LoginRequired()

    form = await request.form()
    title = str(form.get("title", ""))
    slug = str(form.get("slug", ""))
    template = str(form.get("template", ""))

    errors = validate_title(title) + validate_slug(slug)
    if not is_available_template(template):
        errors.append(ERROR_TEMPLATE_UNKNOWN)
    if not validate_slug(slug) and is_slug_taken(slug):
        errors.append(ERROR_SLUG_TAKEN)

    if errors:
        return _form_response(
            request,
            title=title,
            slug=slug,
            template=template,
            errors=errors,
        )

    clean_title = title.strip()
    try:
        draft_html = render_template_draft(
            template, title=clean_title, tutor_id=tutor_id
        )
    except Exception:
        # Рендер идёт до записи: при сбое на диске ничего не появилось.
        logger.exception(
            "Не удалось отрендерить черновик лендинга «%s»", template
        )
        return _form_response(
            request,
            title=title,
            slug=slug,
            template=template,
            errors=["Не удалось подготовить черновик лендинга."],
        )

    try:
        create_landing(
            slug, title, template, draft_html=draft_html
        )
    except ValueError as error:
        # Гонка двух одновременных созданий с одним слагом: форма
        # возвращает ту же ошибку занятого слага, диск не тронут.
        message = str(error)
        if message not in (ERROR_SLUG_TAKEN,):
            message = ERROR_SLUG_TAKEN
        return _form_response(
            request,
            title=title,
            slug=slug,
            template=template,
            errors=[message],
        )

    redirect_url = f"{CREATE_LANDING_URL}?status=created&slug={slug}"
    if is_htmx(request):
        return HTMLResponse(
            content="",
            headers={"HX-Redirect": redirect_url},
        )
    return RedirectResponse(url=redirect_url, status_code=303)
