"""Редактор лендинга: загрузка черновика и сохранение правок.

`GET /tutor/landing/editor` отдаёт автономную страницу с GrapesJS:
в документ вшиваются тело и первый `<style>` текущего черновика, а скрипты
из тела вырезаются — в редакторе им не место, `landing-auth.js` вернётся
при сохранении. Если черновика ещё нет, он создаётся из шаблона профиля
(как кнопка «Создать черновик» на странице управления).

`POST /tutor/landing/draft` принимает `{html, css}` от `editor.getHtml()` /
`editor.getCss()`, собирает полный документ (`draft_render.py`) и пишет его
в `draft.html`. `<title>` сохраняется из текущего черновика, тег
`landing-auth.js` гарантируется идемпотентно.

Фича доступна только в сингл-режиме: каждый роут начинается с
`_ensure_landing_enabled()` и в мульти-режиме отвечает 404 — до любого
обращения к диску. `tutor_id` берётся только из сессии.
"""

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.common.access import LoginRequired, require_tutor_id
from app.database import get_db
from app.landing.services.access import landing_enabled, resolve_landing
from app.landing.services.blocks import landing_blocks
from app.landing.services.draft_render import (
    css_for_editor,
    extract_body,
    extract_first_style,
    render_draft_document,
    strip_scripts,
)
from app.landing.services.landing_meta import MAIN_SLUG
from app.landing.services.storage import is_asset_name
from app.landing.services.template import (
    public_page_url,
    render_course_draft,
    save_default_draft,
)
from app.landing.views.assets import ASSET_URL_PREFIX
from app.templating import templates
from app.tutor.models.tutor import Tutor

router = APIRouter()

EDITOR_URL = "/tutor/landing/editor"
DRAFT_URL = "/tutor/landing/draft"


class DraftPayload(BaseModel):
    """Тело запроса сохранения: HTML и CSS из GrapesJS."""

    html: str = ""
    css: str = ""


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


@router.get(EDITOR_URL, response_class=HTMLResponse)
def landing_editor(
    request: Request,
    slug: str = "",
    db: Session = Depends(get_db),
    tutor_id: str = Depends(require_tutor_id),
) -> HTMLResponse:
    """Полноэкранный редактор с черновиком выбранного лендинга.

    Черновика нет — он создаётся: у главного из шаблона профиля, у
    курсового из его собственного `meta.template` с названием из меты.
    Если шаблон курсового недоступен, без черновика отвечаем 404 и файлов
    не создаём; с существующим черновиком редактор открывается как обычно.
    """
    _ensure_landing_enabled()
    tutor = _tutor_or_login(db, tutor_id)

    storage, meta = resolve_landing(slug)
    is_course = storage.slug != MAIN_SLUG
    draft_html = storage.read_draft_html()
    if draft_html is None:
        if is_course:
            draft_html = render_course_draft(meta, tutor_id=tutor.id)
            if draft_html is None:
                raise HTTPException(status_code=404)
            storage.save_draft(draft_html)
        else:
            draft_html = save_default_draft(tutor)

    # Текущие картинки лендинга: Asset Manager GrapesJS показывает их в
    # модальном окне, а ссылки в HTML абсолютные — `/` и предпросмотр
    # показывают одну и ту же страницу.
    assets = [
        {"src": f"{ASSET_URL_PREFIX}{name}", "type": "image"}
        for name in storage.list_assets()
        if is_asset_name(name)
    ]

    # Слаг курсового идёт в ссылки панели и запрос сохранения; у главного
    # адреса остаются прежними, без `?slug=`.
    slug_suffix = f"?slug={storage.slug}" if is_course else ""
    response = templates.TemplateResponse(
        request,
        "landing/editor.html",
        {
            "tutor": tutor,
            "assets": assets,
            "slug": storage.slug if is_course else "",
            "slug_suffix": slug_suffix,
            "is_course": is_course,
            "landing_title": meta.title,
            # Набор блоков для панели GrapesJS. CTA внутри блоков ведёт на
            # публичную страницу записи этого репетитора.
            "blocks": landing_blocks(public_page_url(tutor.id)),
            "draft": {
                "body": strip_scripts(extract_body(draft_html)),
                # CSSOM GrapesJS теряет сокращения с var(): редактор
                # получает их развёрнутыми в длинные свойства.
                "css": css_for_editor(extract_first_style(draft_html)),
            },
        },
    )
    # Черновик меняется после каждого сохранения: страница редактора не
    # должна показывать старую версию из кэша.
    response.headers["Cache-Control"] = "no-store"
    return response


@router.post(DRAFT_URL)
def landing_save_draft(
    payload: DraftPayload,
    slug: str = "",
    db: Session = Depends(get_db),
    tutor_id: str = Depends(require_tutor_id),
    _enabled: None = Depends(_ensure_landing_enabled),
) -> JSONResponse:
    """Собирает полный документ из HTML/CSS редактора и пишет черновик.

    Проверка режима оформлена зависимостью, а не вызовом в теле: FastAPI
    валидирует тело запроса до входа в функцию, и в мульти-режиме
    невалидное тело дало бы 422 вместо ожидаемого 404.
    """
    tutor = _tutor_or_login(db, tutor_id)

    storage, meta = resolve_landing(slug)
    fallback_title = meta.title if storage.slug != MAIN_SLUG else None
    document = render_draft_document(
        tutor,
        html=payload.html,
        css=payload.css,
        existing_html=storage.read_draft_html(),
        fallback_title=fallback_title,
    )
    storage.save_draft(document)
    return JSONResponse(
        {"message": "Сохранено"},
        headers={"Cache-Control": "no-store"},
    )
