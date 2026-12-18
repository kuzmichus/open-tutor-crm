"""Публичная страница курсового лендинга: `GET /lp/<slug>`.

Страница отдаётся файлом `index.html` своего каталога как есть —
`text/html`, без рендера и без сессии, как главная с `/`. Поэтому
`Cache-Control: no-cache` обязателен: свежая публикация должна быть видна
сразу.

Все отказы — 404 через общий обработчик (кастомная страница 404): не
существование, невалидный слаг, `main` (у главного лендинга один адрес `/`),
битая мета и отсутствие публикации неразличимы для внешнего наблюдателя.
"""

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from app.landing.services.access import published_landing
from app.landing.services.landing_meta import MAIN_SLUG

router = APIRouter()

# Страница публикуется заново при каждой правке: браузер обязан сверять её
# с сервером, иначе обновление лендинга не видно сразу.
_LANDING_HEADERS = {"Cache-Control": "no-cache"}


@router.get("/lp/{slug}")
def public_landing(slug: str) -> FileResponse:
    """Опубликованный курсовой лендинг; всё остальное — 404."""
    if slug == MAIN_SLUG:
        raise HTTPException(status_code=404)

    page = published_landing(slug)
    if page is None:
        raise HTTPException(status_code=404)

    return FileResponse(
        page,
        media_type="text/html",
        headers=_LANDING_HEADERS,
    )
