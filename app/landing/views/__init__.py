"""Сборка роутера модуля лендинга.

Публичная поверхность — картинки (`/landing-assets/...`) и опубликованные
курсовые страницы (`/lp/<slug>`). Опубликованную страницу с `/` отдаёт
общий роутер (`app/common/views/index.py`): корень принадлежит ему, и
лендинг лишь перехватывает ответ, когда страница опубликована. Остальное —
поверхность репетитора: управление (`/tutor/landing`), предпросмотр и
редактор (`/tutor/landing/editor`).
"""

from fastapi import APIRouter

from app.landing.views import (
    assets,
    create_landing,
    delete_landing,
    editor,
    new_landing,
    page,
    public_page,
    rename_landing,
    rename_landing_submit,
)

router = APIRouter()

router.include_router(assets.router)
router.include_router(public_page.router)
# Статические `/tutor/landing/new`, `/rename`, `/delete` — до маршрутов
# с параметрами.
router.include_router(new_landing.router)
router.include_router(create_landing.router)
router.include_router(rename_landing.router)
router.include_router(rename_landing_submit.router)
router.include_router(delete_landing.router)
router.include_router(page.router)
router.include_router(editor.router)
