"""Удаление курсового лендинга (`POST /tutor/landing/delete?slug=<slug>`).

Каталог лендинга удаляется целиком, общий `assets/` и другие лендинги не
трогаются. Главный лендинг (без `slug` или `slug=main`), неизвестный,
невалидный слаг и каталог без читаемой `meta.json` отвечают 404: до
`shutil.rmtree` доходит только лендинг, который действительно существует.
После успеха htmx получает `HX-Redirect` на список с плашкой `deleted`,
обычная форма — 303 туда же: без JS браузер не должен остаться на пустом
ответе POST.
"""

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.common.access import require_tutor_id
from app.common.responses import is_htmx
from app.landing.services.access import landing_enabled, resolve_course_landing
from app.landing.services.storage import delete_landing

router = APIRouter()

DELETE_LANDING_URL = "/tutor/landing/delete"
LANDING_URL = "/tutor/landing"


@router.post(DELETE_LANDING_URL)
def delete_landing_view(
    request: Request,
    slug: str = "",
    tutor_id: str = Depends(require_tutor_id),
):
    """Удаляет каталог курсового лендинга; главный удалить нельзя."""
    if not landing_enabled():
        raise HTTPException(status_code=404)
    storage, _ = resolve_course_landing(slug)
    delete_landing(storage.slug)
    redirect_url = f"{LANDING_URL}?status=deleted&slug={storage.slug}"
    if is_htmx(request):
        return HTMLResponse(content="", headers={"HX-Redirect": redirect_url})
    return RedirectResponse(url=redirect_url, status_code=303)