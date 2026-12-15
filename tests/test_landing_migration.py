"""Тесты ленивой миграции старой раскладки `LANDING_ROOT` в `main/`.

Миграция вызывается при каждом обращении к хранилищу и должна быть
идемпотентной, безопасной для параллельных воркеров и не терять данные при
конфликте: файл, уже лежащий в `main/`, не перезаписывается.
"""

import logging
import os
import threading
from contextlib import contextmanager

import pytest
from app.config import settings
from app.landing.services.landing_meta import MAIN_TITLE
from app.landing.services import storage as storage_module
from app.landing.services.storage import (
    LEGACY_FILE_NAMES,
    LandingStorage,
    get_storage,
    migrate_legacy_layout,
)


def _write_legacy(root) -> None:
    """Кладёт в корень файлы старой раскладки и общий пул картинок."""
    root.mkdir(parents=True)
    for name in LEGACY_FILE_NAMES:
        (root / name).write_text(f"старый {name}", encoding="utf-8")
    (root / "assets").mkdir()
    (root / "assets" / "picture.png").write_bytes(b"\x89PNG")


def test_migration_moves_legacy_files_and_keeps_assets(tmp_path, caplog):
    """Три файла уезжают в `main/`, `assets/` остаётся, мета появляется."""
    root = tmp_path / "landing"
    _write_legacy(root)

    with caplog.at_level(logging.INFO, logger="landing"):
        migrate_legacy_layout(root)

    for name in LEGACY_FILE_NAMES:
        assert not (root / name).exists()
        assert (root / "main" / name).read_text(encoding="utf-8") == (
            f"старый {name}"
        )
        assert name in caplog.text
    assert (root / "assets" / "picture.png").is_file()
    meta = LandingStorage(root).read_meta()
    assert meta is not None
    assert meta.title == MAIN_TITLE
    assert meta.created_at is not None


def test_migration_of_empty_root_does_nothing(tmp_path, caplog):
    """Пустой корень не создаётся, в лог ничего не пишется."""
    root = tmp_path / "landing"

    with caplog.at_level(logging.DEBUG, logger="landing"):
        migrate_legacy_layout(root)

    assert not root.exists()
    assert caplog.text == ""


def test_repeated_migration_is_idempotent(tmp_path, caplog):
    """Повторный запуск не меняет файлы и не пишет в лог."""
    root = tmp_path / "landing"
    _write_legacy(root)
    migrate_legacy_layout(root)
    snapshot = {
        path.relative_to(root): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file()
    }
    caplog.clear()

    with caplog.at_level(logging.DEBUG, logger="landing"):
        migrate_legacy_layout(root)

    assert {
        path.relative_to(root): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file()
    } == snapshot
    assert caplog.text == ""


def test_missing_source_is_not_an_error(tmp_path, monkeypatch):
    """Источник забрал параллельный воркер — `FileNotFoundError` не всплывает."""
    root = tmp_path / "landing"
    _write_legacy(root)

    real_replace = os.replace

    def racing_replace(source, target):
        # Исчезает только файл старой раскладки в корне: запись меты идёт
        # через тот же os.replace и должна работать.
        if storage_module.Path(source).parent == root.resolve():
            raise FileNotFoundError(source)
        return real_replace(source, target)

    monkeypatch.setattr(storage_module.os, "replace", racing_replace)

    migrate_legacy_layout(root)

    # Файлы остались (перенос не удался), но мета записана и ошибки нет.
    assert (root / "index.html").is_file()
    assert (root / "main" / "meta.json").is_file()


def test_conflict_keeps_existing_main_file(tmp_path, caplog):
    """Файл в `main/` не перезаписывается, файл корня остаётся, WARNING."""
    root = tmp_path / "landing"
    _write_legacy(root)
    (root / "main").mkdir()
    (root / "main" / "index.html").write_text("новая", encoding="utf-8")

    with caplog.at_level(logging.WARNING, logger="landing"):
        migrate_legacy_layout(root)

    assert (root / "main" / "index.html").read_text(encoding="utf-8") == "новая"
    assert (root / "index.html").read_text(encoding="utf-8") == (
        "старый index.html"
    )
    assert "index.html" in caplog.text
    # Остальные файлы перенеслись, несмотря на один конфликт.
    assert not (root / "draft.html").exists()


def test_legacy_conflict_does_not_republish_after_unpublish(
    tmp_path, monkeypatch, caplog
):
    """Остаток конфликта в корне не возвращает снятую публикацию.

    Маркер завершённой миграции отличает «конфликт уже обработан» от
    «файл ещё не перенесён»: иначе после `unpublish()` следующий
    `get_storage()` забрал бы старый `index.html` из корня и опубликовал его.
    """
    root = tmp_path / "landing"
    _write_legacy(root)
    (root / "main").mkdir()
    (root / "main" / "index.html").write_text("новая", encoding="utf-8")
    monkeypatch.setattr(settings, "landing_root", str(root))

    storage = get_storage()
    assert storage.has_published() is True
    assert (root / storage_module.MIGRATION_MARKER_NAME).is_file()

    storage.unpublish()
    caplog.clear()

    with caplog.at_level(logging.DEBUG, logger="landing"):
        storage = get_storage()

    assert storage.has_published() is False
    assert not (root / "main" / "index.html").exists()
    # Конфликтный файл остаётся на месте и не трогает `main/`.
    assert (root / "index.html").read_text(encoding="utf-8") == (
        "старый index.html"
    )
    assert caplog.text == ""


def test_late_worker_rechecks_marker_inside_lock(tmp_path, monkeypatch):
    """Запоздавший воркер не восстанавливает снятую публикацию.

    Чередование: воркер A задержался до получения блокировки, воркер B
    завершил миграцию с конфликтом `index.html` и поставил маркер, затем
    страницу сняли с публикации. A после получения блокировки обязан
    перепроверить маркер и не переносить конфликтный файл из корня.
    """
    root = tmp_path / "landing"
    _write_legacy(root)
    (root / "main").mkdir()
    (root / "main" / "index.html").write_text("новая", encoding="utf-8")
    monkeypatch.setattr(settings, "landing_root", str(root))

    original_lock = storage_module._migration_lock
    worker_paused = threading.Event()
    resume_worker = threading.Event()
    first_call = True

    @contextmanager
    def delayed_lock(base):
        nonlocal first_call
        if first_call:
            first_call = False
            worker_paused.set()
            assert resume_worker.wait(timeout=5)
        with original_lock(base):
            yield

    monkeypatch.setattr(storage_module, "_migration_lock", delayed_lock)

    errors: list[BaseException] = []

    def late_worker() -> None:
        try:
            migrate_legacy_layout(root)
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    worker = threading.Thread(target=late_worker)
    worker.start()
    try:
        assert worker_paused.wait(timeout=5)

        # Другой воркер завершает миграцию, после чего публикацию снимают.
        migrate_legacy_layout(root)
        storage = get_storage()
        storage.unpublish()
    finally:
        resume_worker.set()
        worker.join(timeout=5)

    assert not worker.is_alive()
    assert errors == []
    storage = get_storage()
    assert storage.has_published() is False
    assert not (root / "main" / "index.html").exists()
    assert (root / "index.html").read_text(encoding="utf-8") == (
        "старый index.html"
    )


def test_migration_lock_is_exclusive_between_workers(tmp_path, monkeypatch):
    """Пока один воркер мигрирует, второй не может войти в критическую секцию."""
    fcntl = pytest.importorskip("fcntl")
    root = tmp_path / "landing"
    _write_legacy(root)

    original_lock = storage_module._migration_lock
    lock_held = threading.Event()
    release = threading.Event()

    @contextmanager
    def paused_lock(base):
        with original_lock(base):
            lock_held.set()
            assert release.wait(timeout=5)
            yield

    monkeypatch.setattr(storage_module, "_migration_lock", paused_lock)
    worker = threading.Thread(target=migrate_legacy_layout, args=(root,))
    worker.start()
    try:
        assert lock_held.wait(timeout=5)
        fd = os.open(root, os.O_RDONLY)
        try:
            with pytest.raises(BlockingIOError):
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            os.close(fd)
    finally:
        release.set()
        worker.join(timeout=5)
    assert not worker.is_alive()


def test_interrupted_migration_is_retried(tmp_path, monkeypatch):
    """Без маркера следующий запуск доводит миграцию до конца."""
    root = tmp_path / "landing"
    _write_legacy(root)
    (root / "main").mkdir()
    (root / "main" / "index.html").write_text("новая", encoding="utf-8")

    original_write_meta = LandingStorage.write_meta

    def failing_write_meta(self, meta):
        raise RuntimeError("обрыв")

    monkeypatch.setattr(LandingStorage, "write_meta", failing_write_meta)
    with pytest.raises(RuntimeError):
        migrate_legacy_layout(root)

    assert not (root / storage_module.MIGRATION_MARKER_NAME).exists()

    monkeypatch.setattr(LandingStorage, "write_meta", original_write_meta)
    migrate_legacy_layout(root)

    assert (root / storage_module.MIGRATION_MARKER_NAME).is_file()
    assert (root / "main" / "meta.json").is_file()
    assert (root / "index.html").is_file()


def test_interrupted_migration_without_sources_is_completed(
    tmp_path, monkeypatch
):
    """Обрыв после переноса последнего HTML: повтор дописывает мету и маркер."""
    root = tmp_path / "landing"
    root.mkdir()
    (root / "index.html").write_text("старый index.html", encoding="utf-8")

    original_write_meta = LandingStorage.write_meta

    def failing_write_meta(self, meta):
        raise RuntimeError("обрыв")

    monkeypatch.setattr(LandingStorage, "write_meta", failing_write_meta)
    with pytest.raises(RuntimeError):
        migrate_legacy_layout(root)

    assert (root / "main" / "index.html").is_file()
    assert not (root / "index.html").exists()
    assert not (root / "main" / "meta.json").exists()
    assert not (root / storage_module.MIGRATION_MARKER_NAME).exists()

    monkeypatch.setattr(LandingStorage, "write_meta", original_write_meta)
    migrate_legacy_layout(root)

    assert (root / "main" / "meta.json").is_file()
    assert (root / storage_module.MIGRATION_MARKER_NAME).is_file()
    assert LandingStorage(root).has_published() is True


def test_reupgrade_after_documented_rollback_migrates_again(
    tmp_path, monkeypatch
):
    """После отката с удалением маркера повторное обновление снова переносит файлы."""
    root = tmp_path / "landing"
    _write_legacy(root)
    migrate_legacy_layout(root)

    # Ручной откат по README/CHANGELOG: вернуть HTML в корень и удалить маркер.
    for name in LEGACY_FILE_NAMES:
        os.replace(root / "main" / name, root / name)
    (root / storage_module.MIGRATION_MARKER_NAME).unlink()
    monkeypatch.setattr(settings, "landing_root", str(root))

    storage = get_storage()

    assert storage.has_published() is True
    assert (root / "main" / "index.html").is_file()
    assert not (root / "index.html").exists()
    assert (root / storage_module.MIGRATION_MARKER_NAME).is_file()


def test_meta_is_written_after_files(tmp_path, monkeypatch):
    """К мете все перенесённые файлы уже лежат в `main/`."""
    root = tmp_path / "landing"
    _write_legacy(root)
    observed: dict[str, list[bool]] = {}

    original_write_meta = LandingStorage.write_meta

    def spy(self, meta):
        observed["files"] = [
            (self.landing_dir / name).is_file() for name in LEGACY_FILE_NAMES
        ]
        return original_write_meta(self, meta)

    monkeypatch.setattr(LandingStorage, "write_meta", spy)

    migrate_legacy_layout(root)

    assert observed["files"] == [True, True, True]


def test_get_storage_runs_migration(tmp_path, monkeypatch):
    """`get_storage()` — точка входа миграции для живого приложения."""
    root = tmp_path / "landing"
    _write_legacy(root)
    monkeypatch.setattr(settings, "landing_root", str(root))

    storage = get_storage()

    assert storage.draft_path == root.resolve() / "main" / "draft.html"
    assert storage.has_draft() is True
    assert storage.meta_path.is_file()
    assert not (root / "draft.html").exists()


def test_get_storage_keeps_assets_address(tmp_path, monkeypatch):
    """После миграции картинки остаются в общем пуле по прежнему пути."""
    root = tmp_path / "landing"
    _write_legacy(root)
    monkeypatch.setattr(settings, "landing_root", str(root))

    storage = get_storage()

    assert storage.assets_dir == root.resolve() / "assets"
    assert storage.list_assets() == ["picture.png"]