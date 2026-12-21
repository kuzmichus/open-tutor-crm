"""Управляющая страница лендинга: единый список и действия главного лендинга.

`GET /tutor/landing` — единственная точка входа репетитора в лендинг.
Страница показывает заголовок «Лендинги» и один список: первой строкой
главный лендинг с бейджем «главная» и прежними действиями (предпросмотр,
публикация, снятие с публикации, редактор, вернуть шаблон / создать
черновик), ниже — курсовые лендинги от новых к старым.

Фича доступна только в сингл-режиме: каждый роут начинается с
`_ensure_landing_enabled()` и в мульти-режиме отвечает 404 — до любого
обращения к диску. Проверка стоит и на POST: иначе страницу можно было бы
опубликовать прямым запросом в обход интерфейса.

`tutor_id` берётся только из сессии (`require_tutor_id`), поэтому чужие
данные в шаблон и на диск не попадают. Полноэкранный редактор живёт в
отдельном роутере (`app/landing/views/editor.py`), кнопка «Редактировать»
ведёт на `/tutor/landing/editor`, а форма создания курсового лендинга —
в `new_landing.py` / `create_landing.py`.
"""

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.common.access import LoginRequired, require_tutor_id
from app.database import get_db
from app.landing.services.access import landing_enabled, resolve_landing
from app.landing.services.landing_meta import MAIN_SLUG, LandingMeta
from app.landing.services.slug import validate_slug
from app.landing.services.storage import get_storage, list_landings
from app.landing.services.template import (
    STATUS_PUBLISHED,
    page_state,
    save_course_draft,
    save_default_draft,
)
from app.templating import templates
from app.tutor.models.tutor import Tutor

router = APIRouter()

LANDING_URL = "/tutor/landing"

# Плашки после действий главного лендинга: `?status=` — значение из
# редиректа, текст — то, что видит репетитор. Неизвестное значение не
# показывает ничего.
_STATUS_MESSAGES = {
    STATUS_PUBLISHED: "Страница опубликована — она открывается на главной.",
    "unpublished": "Страница снята с публикации.",
    "reset": "Черновик создан заново из профиля.",
    "no-draft": "Черновика пока нет — сначала создайте его из профиля.",
}

# Плашки после действий курсового лендинга: текст указывает адрес
# `/lp/<slug>`, чтобы репетитор видел, где открывается страница.
_COURSE_STATUS_MESSAGES = {
    STATUS_PUBLISHED: "Страница опубликована — она открывается на /lp/{slug}.",
    "unpublished": "Страница снята с публикации (/lp/{slug}).",
    "reset": "Черновик создан заново из шаблона лендинга.",
    "reset-unavailable": "Шаблон лендинга недоступен — черновик не изменён.",
    "no-draft": "Черновика пока нет — сначала создайте его из профиля.",
    "renamed": "Слаг изменён — страница доступна по /lp/{slug}.",
    "deleted": "Лендинг /lp/{slug} удалён.",
}

# «no-draft» и «reset-unavailable» — не успех, а подсказка/ошибка:
# показываем как ошибку.
_ERROR_STATUSES = frozenset({"no-draft", "reset-unavailable"})


def _ensure_landing_enabled() -> None:
    """404 в мульти-режиме: фича существует только в сингл-установке."""
    if not landing_enabled():
        raise HTTPException(status_code=404)


def _tutor_or_login(db: Session, tutor_id: str) -> Tutor:
    """Репетитор из сессии; удалённый аккаунт — как отсутствие входа."""
    tutor = db.get(Tutor, tutor_id)
    if tutor is None:
        raise LoginRequired()
    return tutor


def _landing_item(meta: LandingMeta) -> dict:
    """Строка списка лендингов: мета, состояние и публичный адрес."""
    state = page_state(get_storage(meta.slug))
    return {
        "meta": meta,
        "status": state["status"],
        "published": state["published"],
        "has_draft": state["has_draft"],
        "url": f"/lp/{meta.slug}",
        "is_main": meta.slug == MAIN_SLUG,
    }


def _is_course_slug(slug: str) -> bool:
    """True, если `slug` — валидный курсовой слаг (не пустой и не `main`)."""
    return bool(slug) and slug != MAIN_SLUG and not validate_slug(slug)


def _status_message(
    status: str,
    slug: str,
    landings: list[LandingMeta],
    *,
    slug_provided: bool,
) -> str:
    """Плашка по `?status=` и `?slug=`; пустая строка — не показывать.

    Прежние тексты главного лендинга показываются только когда `slug`
    вообще не передан: действия с главным редиректят без него. Явно
    переданный пустой, `main`, невалидный или зарезервированный слаг — это
    не главный лендинг, и плашку показывать нельзя, иначе сообщение из
    подделанной query-строки выглядело бы успехом. Для курсового тексты
    содержат `/lp/<slug>`, но показываются только если слаг есть среди
    лендингов. Исключение — `deleted`: лендинга уже нет, поэтому хватает
    валидного формата слага.
    """
    if status == "created":
        if not _is_course_slug(slug):
            return ""
        course_slugs = {
            meta.slug for meta in landings if meta.slug != MAIN_SLUG
        }
        if slug not in course_slugs:
            return ""
        return f"Лендинг создан: /lp/{slug}"

    if not slug_provided:
        return _STATUS_MESSAGES.get(status, "")

    if not _is_course_slug(slug):
        return ""

    if status == "deleted":
        return f"Лендинг /lp/{slug} удалён."

    if slug not in {meta.slug for meta in landings}:
        return ""
    template = _COURSE_STATUS_MESSAGES.get(status)
    return template.format(slug=slug) if template else ""


def _status_redirect(status: str, storage) -> RedirectResponse:
    """303 на список; курсовому добавляется `slug`, главному — нет."""
    url = f"{LANDING_URL}?status={status}"
    if storage.slug != MAIN_SLUG:
        url += f"&slug={storage.slug}"
    return RedirectResponse(url=url, status_code=303)


@router.get(LANDING_URL, response_class=HTMLResponse)
def landing_page(
    request: Request,
    status: str = "",
    slug: str = "",
    db: Session = Depends(get_db),
    tutor_id: str = Depends(require_tutor_id),
) -> HTMLResponse:
    """Страница управления: список лендингов и плашка после действия."""
    _ensure_landing_enabled()
    tutor = _tutor_or_login(db, tutor_id)

    # Ленивая миграция старой раскладки должна пройти до чтения перечня:
    # иначе мета главного прочитается без created_at, а файлы перенесутся
    # уже внутри _landing_item() — и дата на первом открытии пропадёт.
    get_storage()
    landings = list_landings()
    items = [_landing_item(meta) for meta in landings]
    main_item = items[0]
    course_items = items[1:]
    message = _status_message(
        status,
        slug,
        landings,
        # Отличаем отсутствие параметра от явного `?slug=main` или
        # `?slug=`: только отсутствие означает действие с главным.
        slug_provided="slug" in request.query_params,
    )

    return templates.TemplateResponse(
        request,
        "landing/page.html",
        {
            "active_page": "landing",
            "user_name": tutor.name,
            "user_role": "Владелец",
            "tutor": tutor,
            "main": main_item,
            "courses": course_items,
            "message": message,
            "message_is_error": status in _ERROR_STATUSES,
        },
    )


@router.get(f"{LANDING_URL}/preview", response_class=FileResponse)
def landing_preview(
    slug: str = "",
    tutor_id: str = Depends(require_tutor_id),
) -> FileResponse:
    """Черновик выбранного лендинга; нет черновика — 404."""
    _ensure_landing_enabled()
    storage, _ = resolve_landing(slug)
    path = storage.draft_path
    if not path.is_file():
        raise HTTPException(status_code=404)
    # Черновик меняется при каждой правке, поэтому браузер обязан
    # сверять его с сервером, как и опубликованную страницу с `/`.
    return FileResponse(
        path,
        media_type="text/html",
        headers={"Cache-Control": "no-cache"},
    )


@router.post(f"{LANDING_URL}/publish")
def landing_publish(
    slug: str = "",
    tutor_id: str = Depends(require_tutor_id),
) -> RedirectResponse:
    """Публикует черновик; публиковать нечего — подсказка, а не ошибка."""
    _ensure_landing_enabled()
    storage, _ = resolve_landing(slug)
    published = storage.publish()
    status = STATUS_PUBLISHED if published else "no-draft"
    return _status_redirect(status, storage)


@router.post(f"{LANDING_URL}/unpublish")
def landing_unpublish(
    slug: str = "",
    tutor_id: str = Depends(require_tutor_id),
) -> RedirectResponse:
    """Снимает страницу с публикации, не трогая черновик и бэкап."""
    _ensure_landing_enabled()
    storage, _ = resolve_landing(slug)
    storage.unpublish()
    return _status_redirect("unpublished", storage)


@router.post(f"{LANDING_URL}/reset")
def landing_reset(
    slug: str = "",
    db: Session = Depends(get_db),
    tutor_id: str = Depends(require_tutor_id),
) -> RedirectResponse:
    """Перезаписывает черновик шаблоном профиля или самого лендинга."""
    _ensure_landing_enabled()
    tutor = _tutor_or_login(db, tutor_id)
    storage, meta = resolve_landing(slug)
    if storage.slug == MAIN_SLUG:
        save_default_draft(tutor)
        status = "reset"
    elif save_course_draft(storage, meta, tutor.id):
        status = "reset"
    else:
        # Шаблон курсового недоступен: черновик не трогаем, сообщаем ошибкой.
        status = "reset-unavailable"
    return _status_redirect(status, storage)
