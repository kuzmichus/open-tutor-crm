"""Публичный доступ к лендингу: включена ли фича и что отдавать наружу.

Лендинг существует только в сингл-режиме: в мульти-установке публичной
страницы репетитора нет, и корень по-прежнему ведёт в личный кабинет.

Слаг `main` — главный лендинг с единственным адресом `/`; остальные слаги —
курсовые страницы `/lp/<slug>`. Слаг курсового проверяется правилами до
обращения к диску: невалидное или зарезервированное имя не должно даже
превращаться в путь.

`settings` читается в момент вызова, а не при импорте: тесты подменяют
значение через `monkeypatch`, а владелец сервера меняет режим переменной
окружения и перезапуском приложения (как `registration_mode`).
"""

from pathlib import Path

from fastapi import HTTPException

from app.config import settings
from app.landing.services.landing_meta import MAIN_SLUG, LandingMeta
from app.landing.services.slug import validate_slug
from app.landing.services.storage import LandingStorage, get_storage


def landing_enabled() -> bool:
    """True, если фича лендинга включена (сингл-режим)."""
    return settings.single_mode


def published_landing(slug: str = MAIN_SLUG) -> Path | None:
    """Путь к опубликованной странице либо `None` — отдавать нечего.

    `None` в случаях: фича выключена (мульти-режим), слаг курсового не
    проходит правила, у курсового нет читаемой меты (лендинг не считается
    существующим) или страница ещё не публиковалась. У главного проверяется
    только `main/index.html`: его мета не может закрыть доступ к `/`.

    Вьюха корня вызывает функцию без аргументов и в обоих случаях отвечает
    прежним редиректом на `/tutor/`; `/lp/<slug>` отвечает 404.
    """
    if not landing_enabled():
        return None
    if slug != MAIN_SLUG and validate_slug(slug):
        return None
    storage = get_storage(slug)
    if slug != MAIN_SLUG and storage.read_meta() is None:
        return None
    return storage.index_path if storage.has_published() else None


def resolve_landing(slug: str = "") -> tuple[LandingStorage, LandingMeta]:
    """Хранилище и мета лендинга для управляющего маршрута (`?slug=`).

    Пустой слаг и `main` — главный лендинг (обратная совместимость прежних
    адресов без параметра). Курсовой слаг проверяется `validate_slug` до
    превращения в путь, а каталог без читаемой `meta.json` лендингом не
    считается. Любой отказ — 404: невалидный, неизвестный и зарезервированный
    слаг неразличимы, и диск при отказе не меняется.
    """
    if not slug or slug == MAIN_SLUG:
        storage = get_storage(MAIN_SLUG)
        meta = storage.read_meta()
        # У главного мета есть всегда: без файла — мета по умолчанию.
        assert meta is not None
        return storage, meta
    if validate_slug(slug):
        raise HTTPException(status_code=404)
    storage = get_storage(slug)
    meta = storage.read_meta()
    if meta is None:
        raise HTTPException(status_code=404)
    return storage, meta


def resolve_course_landing(slug: str = "") -> tuple[LandingStorage, LandingMeta]:
    """Курсовой лендинг для удаления и смены слага.

    Главный лендинг (пустой слаг или `main`) этими действиями не трогается:
    удалять `/` и менять его внутренний слаг нельзя — 404, как и для любого
    другого отказа.
    """
    if not slug or slug == MAIN_SLUG:
        raise HTTPException(status_code=404)
    return resolve_landing(slug)
