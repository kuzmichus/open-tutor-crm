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

from app.config import settings
from app.landing.services.landing_meta import MAIN_SLUG
from app.landing.services.slug import validate_slug
from app.landing.services.storage import get_storage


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
