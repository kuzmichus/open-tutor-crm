"""Удаление курсового лендинга (`POST /tutor/landing/delete?slug=<slug>`).

Каталог лендинга удаляется целиком, общий `assets/` и другие лендинги не
трогаются. Главный лендинг (без `slug` или `slug=main`), неизвестный,
невалидный слаг и каталог без читаемой `meta.json` отвечают 404: до
`shutil.rmtree` доходит только лендинг, который действительно существует.
После успеха — 303 на список с плашкой `deleted`.
"""

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import RedirectResponse

from app.common.access import require_tutor_id
from app.landing.services.access import landing_enabled, resolve_course_landing
from app.landing.services.storage import delete_landing

router = APIRouter()

DELETE_LANDING_URL = "/tutor/landing/delete"
LANDING_URL = "/tutor/landing"


@router.post(DELETE_LANDING_URL)
def delete_landing_view(
    slug: str = "",
    tutor_id: str = Depends(require_tutor_id),
) -> RedirectResponse:
    """Удаляет каталог курсового лендинга; главный удалить нельзя."""
    if not landing_enabled():
        raise HTTPException(status_code=404)
    storage, _ = resolve_course_landing(slug)
    delete_landing(storage.slug)
    return RedirectResponse(
        url=f"{LANDING_URL}?status=deleted&slug={storage.slug}",
        status_code=303,
    )