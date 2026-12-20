"""Сохранение нового слага курсового лендинга (`POST /tutor/landing/rename`).

Новый слаг приходит отдельным полем формы `new_slug` (query-параметр
`slug` — текущий лендинг). Проверки и само переименование живут в
домене (`rename_landing`): формат, резерв, совпадение с текущим, занятость
и гонка. Любая ошибка — HTTP 200 с тем же фрагментом формы в `#modal`,
текстом ошибки и введённым значением; диск при этом не меняется. Успех
для htmx — `HX-Redirect`, для обычной формы — 303 на список с плашкой
`renamed` и новым слагом.
"""

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.common.access import require_tutor_id
from app.common.responses import is_htmx
from app.landing.services.access import landing_enabled, resolve_course_landing
from app.landing.services.storage import (
    ERROR_LANDING_NOT_FOUND,
    ERROR_SLUG_UNCHANGED,
    rename_landing,
)
from app.landing.views.rename_landing import (
    RENAME_LANDING_URL,
    form_context,
)
from app.templating import templates

router = APIRouter()

LANDING_URL = "/tutor/landing"


def _form_response(
    request: Request,
    *,
    slug: str,
    title: str,
    new_slug: str,
    errors: list[str],
) -> HTMLResponse:
    """Повторная отрисовка модалки с ошибкой и введённым новым слагом."""
    return templates.TemplateResponse(
        request,
        "landing/_rename_landing.html",
        form_context(
            slug=slug,
            new_slug=new_slug,
            title=title,
            errors=errors,
        ),
    )


@router.post(RENAME_LANDING_URL, response_class=HTMLResponse)
async def rename_landing_submit(
    request: Request,
    slug: str = "",
    tutor_id: str = Depends(require_tutor_id),
):
    """Переименовывает курсовой лендинг; ошибки — форма с текстом."""
    if not landing_enabled():
        raise HTTPException(status_code=404)
    storage, meta = resolve_course_landing(slug)

    form = await request.form()
    new_slug = str(form.get("new_slug", ""))

    try:
        rename_landing(storage.slug, new_slug)
    except ValueError as error:
        message = str(error)
        if message == ERROR_LANDING_NOT_FOUND:
            # Старый каталог исчез между разрешением и переименованием —
            # лендинга больше нет, как и при исходном 404.
            raise HTTPException(status_code=404) from None
        if message == ERROR_SLUG_UNCHANGED:
            errors = [message]
        else:
            errors = [message]
        return _form_response(
            request,
            slug=storage.slug,
            title=meta.title,
            new_slug=new_slug,
            errors=errors,
        )

    redirect_url = f"{LANDING_URL}?status=renamed&slug={new_slug}"
    if is_htmx(request):
        return HTMLResponse(
            content="",
            headers={"HX-Redirect": redirect_url},
        )
    return RedirectResponse(url=redirect_url, status_code=303)
