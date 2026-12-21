"""Тесты дискового хранилища лендинга (`app/landing/services/storage.py`).

Веб здесь не участвует: проверяются пути, ленивое создание каталогов,
публикация с бэкапом, отмена публикации и генерация имён ассетов. Корень —
`tmp_path`, как и в остальных тестах файловых хранилищ.
"""

import json
import logging
from datetime import UTC, datetime
from pathlib import Path

import pytest
from app.config import Settings, settings
from app.landing.services.landing_meta import (
    DEFAULT_TEMPLATE_ID,
    MAIN_SLUG,
    MAIN_TITLE,
    LandingMeta,
)
from app.landing.services.storage import (
    ALLOWED_ASSET_EXTENSIONS,
    ERROR_SLUG_TAKEN,
    ERROR_SLUG_UNCHANGED,
    LandingStorage,
    create_landing,
    delete_landing,
    get_landing,
    is_asset_name,
    is_slug_taken,
    is_valid_asset_content,
    list_landings,
    rename_landing,
)

# --------------------------------------------------------------------------
# Пустой корень: чтения отвечают «нет», каталоги не создаются
# --------------------------------------------------------------------------

def test_empty_root_has_no_draft_and_no_publication(tmp_path):
    """На пустом корне чтения отвечают «нет» без исключений."""
    storage = LandingStorage(tmp_path / "landing")

    assert storage.has_draft() is False
    assert storage.has_published() is False
    assert storage.read_draft_html() is None
    assert storage.list_assets() == []


def test_reads_do_not_create_root(tmp_path):
    """Чтения не создают каталог: установка без лендинга ничего не пишет."""
    root = tmp_path / "landing"
    storage = LandingStorage(root)

    storage.has_draft()
    storage.has_published()
    storage.read_draft_html()
    storage.list_assets()

    assert not root.exists()


def test_paths_live_under_root(tmp_path):
    """Раскладка каталога: файлы главного в `main/`, ассеты в `assets/`."""
    storage = LandingStorage(tmp_path)

    assert storage.landing_dir == tmp_path / "main"
    assert storage.draft_path == tmp_path / "main" / "draft.html"
    assert storage.index_path == tmp_path / "main" / "index.html"
    assert storage.prev_path == tmp_path / "main" / "index.prev.html"
    assert storage.meta_path == tmp_path / "main" / "meta.json"
    assert storage.assets_dir == tmp_path / "assets"


def test_course_landing_paths_live_under_its_slug(tmp_path):
    """Курсовой лендинг живёт в каталоге своего слага, ассеты — общие."""
    storage = LandingStorage(tmp_path, "python-course")

    assert storage.draft_path == tmp_path / "python-course" / "draft.html"
    assert storage.index_path == tmp_path / "python-course" / "index.html"
    assert storage.meta_path == tmp_path / "python-course" / "meta.json"
    assert storage.assets_dir == tmp_path / "assets"


# --------------------------------------------------------------------------
# Черновик
# --------------------------------------------------------------------------

def test_save_and_read_draft_creates_root(tmp_path):
    """Сохранение черновика создаёт корень и читается обратно как UTF-8."""
    root = tmp_path / "nested" / "landing"
    storage = LandingStorage(root)

    storage.save_draft("<h1>Привет</h1>")

    assert root.is_dir()
    assert storage.has_draft() is True
    assert storage.read_draft_html() == "<h1>Привет</h1>"


def test_save_draft_overwrites_previous_version(tmp_path):
    """Повторное сохранение заменяет черновик целиком."""
    storage = LandingStorage(tmp_path)

    storage.save_draft("старый")
    storage.save_draft("новый")

    assert storage.read_draft_html() == "новый"


def test_save_draft_leaves_no_temporary_files(tmp_path):
    """Атомарная запись не оставляет временных файлов в каталоге лендинга."""
    storage = LandingStorage(tmp_path)

    storage.save_draft("<p>x</p>")

    names = sorted(path.name for path in storage.landing_dir.iterdir())
    assert names == ["draft.html", "meta.json"]
    assert all(not name.endswith(".tmp") for name in names)


# --------------------------------------------------------------------------
# Публикация
# --------------------------------------------------------------------------

def test_publish_copies_draft_to_index(tmp_path):
    """Публикация кладёт черновик в `index.html`, черновик остаётся."""
    storage = LandingStorage(tmp_path)
    storage.save_draft("<h1>Лендинг</h1>")

    assert storage.publish() is True

    assert storage.has_published() is True
    assert storage.index_path.read_text(encoding="utf-8") == "<h1>Лендинг</h1>"
    # Черновик не удаляется: редактор продолжает работу после публикации.
    assert storage.read_draft_html() == "<h1>Лендинг</h1>"


def test_publish_without_draft_is_noop(tmp_path):
    """Публиковать нечего — `False`, страница не появляется."""
    storage = LandingStorage(tmp_path)

    assert storage.publish() is False
    assert storage.has_published() is False


def test_publish_moves_previous_publication_to_prev(tmp_path):
    """Перед публикацией текущий `index.html` уходит в `index.prev.html`."""
    storage = LandingStorage(tmp_path)

    storage.save_draft("первая версия")
    storage.publish()
    storage.save_draft("вторая версия")
    storage.publish()

    assert storage.index_path.read_text(encoding="utf-8") == "вторая версия"
    assert storage.prev_path.read_text(encoding="utf-8") == "первая версия"


def test_publish_overwrites_prev_with_previous_publication(tmp_path):
    """Бэкап один: третья публикация перезаписывает `index.prev.html`."""
    storage = LandingStorage(tmp_path)

    for version in ("первая", "вторая", "третья"):
        storage.save_draft(version)
        storage.publish()

    assert storage.index_path.read_text(encoding="utf-8") == "третья"
    assert storage.prev_path.read_text(encoding="utf-8") == "вторая"


def test_first_publish_has_no_prev(tmp_path):
    """Первая публикация бэкап не создаёт: прошлой версии не было."""
    storage = LandingStorage(tmp_path)
    storage.save_draft("единственная")

    storage.publish()

    assert not storage.prev_path.exists()


def test_unpublish_removes_index_but_keeps_prev_and_draft(tmp_path):
    """Отмена публикации убирает `index.html`, бэкап и черновик остаются."""
    storage = LandingStorage(tmp_path)
    storage.save_draft("старая")
    storage.publish()
    storage.save_draft("новая")
    storage.publish()

    storage.unpublish()

    assert storage.has_published() is False
    assert not storage.index_path.exists()
    assert storage.prev_path.read_text(encoding="utf-8") == "старая"
    assert storage.read_draft_html() == "новая"


def test_unpublish_without_publication_is_noop(tmp_path):
    """Повторная отмена публикации — не ошибка."""
    storage = LandingStorage(tmp_path)

    storage.unpublish()

    assert storage.has_published() is False


# --------------------------------------------------------------------------
# Ассеты
# --------------------------------------------------------------------------

def test_save_asset_generates_uuid_name_and_returns_it(tmp_path):
    """Имя ассета — uuid и расширение; исходное имя в путь не попадает."""
    storage = LandingStorage(tmp_path)

    name = storage.save_asset("Моя картинка.PNG", b"\x89PNG")

    assert name.endswith(".png")
    assert "Моя" not in name
    assert is_asset_name(name)
    assert (tmp_path / "assets" / name).read_bytes() == b"\x89PNG"


def test_save_asset_does_not_overwrite_same_filename(tmp_path):
    """Две картинки с одинаковым именем получают разные имена на диске."""
    storage = LandingStorage(tmp_path)

    first = storage.save_asset("photo.png", b"one")
    second = storage.save_asset("photo.png", b"two")

    assert first != second
    assert (tmp_path / "assets" / first).read_bytes() == b"one"
    assert (tmp_path / "assets" / second).read_bytes() == b"two"


@pytest.mark.parametrize(
    "extension",
    sorted(ALLOWED_ASSET_EXTENSIONS),
)
def test_save_asset_accepts_allowed_extensions(tmp_path, extension):
    """Все расширения из allowlist сохраняются."""
    storage = LandingStorage(tmp_path)

    name = storage.save_asset(f"image.{extension.upper()}", b"x")

    assert name.endswith(f".{extension}")
    assert is_asset_name(name)


@pytest.mark.parametrize(
    "filename",
    ["virus.exe", "page.html", "noext", "", "script.js"],
    ids=["exe", "html", "no-ext", "empty", "js"],
)
def test_save_asset_rejects_non_image(tmp_path, filename):
    """Загрузка принимает только картинки: остальное — `ValueError`."""
    storage = LandingStorage(tmp_path)

    with pytest.raises(ValueError):
        storage.save_asset(filename, b"x")


def test_list_assets_returns_saved_names(tmp_path):
    """Список ассетов — только файлы каталога, отсортированные по имени."""
    storage = LandingStorage(tmp_path)
    first = storage.save_asset("a.png", b"a")
    second = storage.save_asset("b.jpg", b"b")

    assert storage.list_assets() == sorted([first, second])


def test_list_assets_ignores_directories(tmp_path):
    """Подкаталог в `assets/` не считается ассетом."""
    storage = LandingStorage(tmp_path)
    (tmp_path / "assets" / "nested").mkdir(parents=True)

    assert storage.list_assets() == []


def test_remove_asset_deletes_file_and_tolerates_missing(tmp_path):
    """Удаление ассета; повторное удаление — не ошибка."""
    storage = LandingStorage(tmp_path)
    name = storage.save_asset("a.png", b"a")

    storage.remove_asset(name)
    storage.remove_asset(name)

    assert storage.list_assets() == []


@pytest.mark.parametrize(
    "name",
    ["../secret.png", "assets/../secret.png", "..", ".", "", "a/b.png"],
    ids=["parent", "nested-parent", "dots", "dot", "empty", "slash"],
)
def test_asset_path_rejects_traversal(tmp_path, name):
    """Имя с разделителями или точками не превращается в путь на диске."""
    storage = LandingStorage(tmp_path)

    with pytest.raises(ValueError):
        storage.asset_path(name)


@pytest.mark.parametrize(
    "name",
    [
        "not-a-uuid.png",
        "0123456789abcdef0123456789abcdef.png",
        "01234567-89ab-cdef-0123-456789abcdef.exe",
        "01234567-89ab-cdef-0123-456789abcdef.png.exe",
        "../01234567-89ab-cdef-0123-456789abcdef.png",
    ],
    ids=["not-uuid", "no-dashes", "bad-ext", "double-ext", "traversal"],
)
def test_is_asset_name_rejects_foreign_names(name):
    """Публичный маршрут принимает только сгенерированные имена."""
    assert is_asset_name(name) is False


@pytest.mark.parametrize(
    ("filename", "content"),
    [
        ("a.png", b"\x89PNG\r\n\x1a\nrest"),
        ("a.jpg", b"\xff\xd8\xff\xe0rest"),
        ("a.jpeg", b"\xff\xd8\xff\xe0rest"),
        ("a.gif", b"GIF87arest"),
        ("a.gif", b"GIF89arest"),
        ("a.webp", b"RIFF\x10\x00\x00\x00WEBPrest"),
        ("a.svg", b'<svg xmlns="http://www.w3.org/2000/svg"/>'),
    ],
    ids=["png", "jpg", "jpeg", "gif87", "gif89", "webp", "svg"],
)
def test_is_valid_asset_content_accepts_matching_files(filename, content):
    """Содержимое совпадает с расширением — файл принимается."""
    assert is_valid_asset_content(filename, content) is True


@pytest.mark.parametrize(
    ("filename", "content"),
    [
        ("a.png", b"plain text"),
        ("a.jpg", b"\x89PNG\r\n\x1a\n"),
        ("a.gif", b"RIFF\x10\x00\x00\x00WEBP"),
        ("a.webp", b"RIFF\x10\x00\x00\x00XXXX"),
        ("a.webp", b"RIFFWEBP"),
        ("a.svg", b""),
        ("a.png", b""),
        ("a.exe", b"\x89PNG\r\n\x1a\n"),
    ],
    ids=[
        "png-text",
        "jpg-png",
        "gif-webp",
        "webp-bad-marker",
        "webp-short",
        "svg-empty",
        "png-empty",
        "unknown-ext",
    ],
)
def test_is_valid_asset_content_rejects_foreign_files(filename, content):
    """Несовпадение сигнатуры, пустое тело и чужое расширение — отказ."""
    assert is_valid_asset_content(filename, content) is False


# --------------------------------------------------------------------------
# Мета лендинга
# --------------------------------------------------------------------------

@pytest.fixture()
def landing_root(tmp_path, monkeypatch):
    """Корень лендингов в настройках на время теста."""
    root = tmp_path / "landing"
    monkeypatch.setattr(settings, "landing_root", str(root))
    return root


def test_main_meta_default_without_catalog(tmp_path):
    """Без `main/` главный лендинг получает мету по умолчанию."""
    root = tmp_path / "landing"
    storage = LandingStorage(root)

    meta = storage.read_meta()

    assert meta == LandingMeta(MAIN_SLUG, MAIN_TITLE, DEFAULT_TEMPLATE_ID, None)
    assert not root.exists()


def test_main_meta_written_on_first_draft(tmp_path):
    """Первая запись создаёт `main/meta.json` с метой по умолчанию."""
    storage = LandingStorage(tmp_path)

    storage.save_draft("<p>x</p>")

    raw = storage.meta_path.read_text(encoding="utf-8")
    data = json.loads(raw)
    assert data["slug"] == MAIN_SLUG
    assert data["title"] == MAIN_TITLE
    assert data["template"] == DEFAULT_TEMPLATE_ID
    assert datetime.fromisoformat(data["created_at"]).tzinfo is not None
    # UTF-8 без экранирования: кириллица лежит как есть.
    assert MAIN_TITLE in raw
    assert "\\u" not in raw
    assert storage.read_meta().created_at is not None


def test_main_meta_written_on_first_publish(tmp_path):
    """Публикация тоже фиксирует мету, даже если черновик положен руками."""
    storage = LandingStorage(tmp_path)
    storage.draft_path.parent.mkdir(parents=True)
    storage.draft_path.write_text("ручной черновик", encoding="utf-8")

    assert storage.publish() is True

    assert storage.meta_path.is_file()


def test_main_broken_meta_falls_back_with_warning(tmp_path, caplog):
    """Повреждённая мета главного не роняет лендинг: мета по умолчанию."""
    root = tmp_path / "landing"
    storage = LandingStorage(root)
    storage.landing_dir.mkdir(parents=True)
    storage.meta_path.write_text("{не json", encoding="utf-8")

    with caplog.at_level(logging.WARNING, logger="landing"):
        meta = storage.read_meta()

    assert meta == storage.default_meta()
    assert "повреждён" in caplog.text


def test_course_meta_written_utf8_and_read_back(tmp_path):
    """Мета курсового пишется UTF-8 без экранирования и читается обратно."""
    storage = LandingStorage(tmp_path, "python-course")
    created = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)

    storage.write_meta(
        LandingMeta("python-course", "Курс Python", "course", created)
    )

    raw = storage.meta_path.read_text(encoding="utf-8")
    assert "Курс Python" in raw
    assert "\\u" not in raw
    assert json.loads(raw)["created_at"] == "2026-01-02T03:04:05+00:00"
    assert storage.read_meta() == LandingMeta(
        "python-course", "Курс Python", "course", created
    )


def test_meta_slug_comes_from_directory_with_warning(tmp_path, caplog):
    """Имя каталога побеждает расходящийся `slug` из меты + WARNING."""
    storage = LandingStorage(tmp_path, "python-course")
    storage.landing_dir.mkdir(parents=True)
    storage.meta_path.write_text(
        json.dumps(
            {
                "slug": "other",
                "title": "Курс",
                "template": "course",
                "created_at": "2026-01-01T00:00:00+00:00",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    with caplog.at_level(logging.WARNING, logger="landing"):
        meta = storage.read_meta()

    assert meta is not None
    assert meta.slug == "python-course"
    assert "other" in caplog.text


@pytest.mark.parametrize("created_at", [None, "не дата"], ids=["missing", "bad"])
def test_meta_created_at_falls_back_to_file_mtime(tmp_path, created_at):
    """Без разборного `created_at` время берётся из mtime файла меты."""
    storage = LandingStorage(tmp_path, "python-course")
    storage.landing_dir.mkdir(parents=True)
    payload = {"slug": "python-course", "title": "Курс", "template": "course"}
    if created_at is not None:
        payload["created_at"] = created_at
    storage.meta_path.write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8"
    )

    meta = storage.read_meta()

    assert meta is not None
    assert meta.created_at == datetime.fromtimestamp(
        storage.meta_path.stat().st_mtime, UTC
    )


@pytest.mark.parametrize(
    "payload",
    [None, "{не json", "[]", '{"title": "", "template": "course"}'],
    ids=["missing", "bad-json", "not-object", "empty-title"],
)
def test_course_invalid_meta_means_no_landing(tmp_path, caplog, payload):
    """Курсовой без валидной меты — `None`, WARNING, файлы не трогаются."""
    storage = LandingStorage(tmp_path, "python-course")
    storage.save_draft("черновик")
    if payload is not None:
        storage.meta_path.write_text(payload, encoding="utf-8")

    with caplog.at_level(logging.WARNING, logger="landing"):
        meta = storage.read_meta()

    assert meta is None
    assert caplog.text
    assert storage.read_draft_html() == "черновик"


# --------------------------------------------------------------------------
# Независимость лендингов
# --------------------------------------------------------------------------

def test_publish_and_unpublish_do_not_touch_other_landings(tmp_path):
    """Публикация и снятие курсового не задевают главный лендинг."""
    main = LandingStorage(tmp_path)
    course = LandingStorage(tmp_path, "python-course")
    main.save_draft("главная")
    course.save_draft("курс")

    main.publish()
    course.publish()
    course.unpublish()

    assert main.has_published() is True
    assert main.index_path.read_text(encoding="utf-8") == "главная"
    assert course.has_published() is False
    assert course.read_draft_html() == "курс"
    assert not course.prev_path.exists()


def test_assets_are_a_shared_pool(tmp_path):
    """Картинки любого лендинга лежат в `root/assets` и видны всем."""
    main = LandingStorage(tmp_path)
    course = LandingStorage(tmp_path, "python-course")

    first = main.save_asset("a.png", b"\x89PNG")
    second = course.save_asset("b.jpg", b"\xff\xd8\xff")

    assert (tmp_path / "assets" / first).is_file()
    assert (tmp_path / "assets" / second).is_file()
    assert not (tmp_path / "main" / "assets").exists()
    assert not (tmp_path / "python-course" / "assets").exists()
    assert main.list_assets() == sorted([first, second])
    assert course.list_assets() == sorted([first, second])


# --------------------------------------------------------------------------
# Создание и перечень лендингов
# --------------------------------------------------------------------------

def test_create_landing_creates_catalog_meta_and_draft(landing_root):
    """Создание пишет каталог, мету и готовый черновик; публикации нет."""
    draft = "<!doctype html><html><body><h1>Курс</h1></body></html>"
    meta = create_landing(
        "python-course", "  Курс Python  ", "course", draft_html=draft
    )

    assert landing_root.joinpath("python-course").is_dir()
    assert meta.slug == "python-course"
    assert meta.title == "Курс Python"
    assert meta.template == "course"
    assert meta.created_at is not None
    storage = LandingStorage(landing_root, "python-course")
    assert storage.meta_path.is_file()
    assert storage.read_meta() == meta
    assert storage.has_draft() is True
    assert storage.read_draft_html() == draft
    assert storage.has_published() is False


def test_create_landing_rejects_taken_slug(landing_root, caplog):
    """Занятый слаг — `ValueError`, мета первого лендинга не меняется."""
    create_landing("python-course", "Первый", "course")
    storage = LandingStorage(landing_root, "python-course")
    before = storage.meta_path.read_text(encoding="utf-8")

    with pytest.raises(ValueError, match=ERROR_SLUG_TAKEN):
        create_landing("python-course", "Второй", "other")

    assert storage.meta_path.read_text(encoding="utf-8") == before


def test_create_landing_rejects_occupied_directory_without_meta(landing_root):
    """Существующий каталог без меты тоже занимает слаг."""
    landing_root.mkdir(parents=True)
    (landing_root / "python-course").mkdir()

    with pytest.raises(ValueError, match=ERROR_SLUG_TAKEN):
        create_landing("python-course", "Курс", "course")


@pytest.mark.parametrize(
    ("slug", "title"),
    [
        ("main", "Курс"),
        ("assets", "Курс"),
        ("lp", "Курс"),
        ("Python", "Курс"),
        ("ab", "Курс"),
        ("python-course", "   "),
        ("python-course", "x" * 101),
    ],
    ids=[
        "reserved-main",
        "reserved-assets",
        "reserved-lp",
        "uppercase",
        "too-short",
        "empty-title",
        "long-title",
    ],
)
def test_create_landing_rejects_invalid_data(landing_root, slug, title):
    """Невалидные слаг или название — `ValueError`, на диске ничего нет."""
    with pytest.raises(ValueError):
        create_landing(slug, title, "course")

    assert not landing_root.exists()


def test_list_landings_orders_main_then_newest_first(landing_root):
    """Перечень: главный, затем курсовые от новых к старым."""
    create_landing("first-course", "Первый", "course")
    create_landing("second-course", "Второй", "course")
    LandingStorage(landing_root, "first-course").write_meta(
        LandingMeta(
            "first-course", "Первый", "course", datetime(2026, 1, 1, tzinfo=UTC)
        )
    )
    LandingStorage(landing_root, "second-course").write_meta(
        LandingMeta(
            "second-course",
            "Второй",
            "course",
            datetime(2026, 1, 2, tzinfo=UTC),
        )
    )

    slugs = [meta.slug for meta in list_landings()]

    assert slugs == [MAIN_SLUG, "second-course", "first-course"]


def test_list_landings_breaks_ties_by_slug(landing_root):
    """При равном времени создания порядок алфавитный по слагу."""
    create_landing("zeta-course", "Зета", "course")
    create_landing("alpha-course", "Альфа", "course")
    same_time = datetime(2026, 1, 1, tzinfo=UTC)
    for slug in ("zeta-course", "alpha-course"):
        LandingStorage(landing_root, slug).write_meta(
            LandingMeta(slug, slug, "course", same_time)
        )

    slugs = [meta.slug for meta in list_landings()]

    assert slugs == [MAIN_SLUG, "alpha-course", "zeta-course"]


def test_list_landings_skips_foreign_entries(landing_root, caplog):
    """Скрытые, файлы, assets, невалидные имена и битые меты пропускаются."""
    landing_root.mkdir(parents=True)
    (landing_root / ".tmp").mkdir()
    (landing_root / "notes.txt").write_text("x", encoding="utf-8")
    (landing_root / "Bad_Name").mkdir()
    (landing_root / "assets").mkdir()
    (landing_root / "broken").mkdir()
    create_landing("python-course", "Курс", "course")

    with caplog.at_level(logging.WARNING, logger="landing"):
        slugs = [meta.slug for meta in list_landings()]

    assert slugs == [MAIN_SLUG, "python-course"]
    assert "broken" in caplog.text


def test_list_landings_on_empty_root_returns_only_main(landing_root):
    """Пустой корень — только главный, каталог не создаётся."""
    metas = list_landings()

    assert [meta.slug for meta in metas] == [MAIN_SLUG]
    assert metas[0].title == MAIN_TITLE
    assert not landing_root.exists()


def test_get_landing_returns_meta_or_none(landing_root):
    """`get_landing` знает главный, созданный курсовой и не знает чужих."""
    assert get_landing(MAIN_SLUG).title == MAIN_TITLE
    assert get_landing("unknown-course") is None
    assert get_landing("Python") is None
    assert get_landing("assets") is None
    assert get_landing("lp") is None

    created = create_landing("python-course", "Курс", "course")

    assert get_landing("python-course") == created


# --------------------------------------------------------------------------
# Удаление и смена слага курсового лендинга
# --------------------------------------------------------------------------

def test_delete_landing_removes_catalog_and_frees_slug(landing_root):
    """Удаление убирает каталог целиком, оставляя ассеты и другие лендинги."""
    main = LandingStorage(landing_root)
    main.save_draft("главная")
    main.publish()
    asset = main.save_asset("a.png", b"\x89PNG")
    create_landing("python-course", "Курс Python", "course", draft_html="<p>1</p>")
    course = LandingStorage(landing_root, "python-course")
    course.publish()

    delete_landing("python-course")

    assert not course.landing_dir.exists()
    assert (landing_root / "assets" / asset).is_file()
    assert main.has_published() is True
    assert main.read_draft_html() == "главная"
    # Слаг снова свободен: каталога больше нет.
    assert is_slug_taken("python-course") is False
    create_landing("python-course", "Новый курс", "course")


@pytest.mark.parametrize(
    "slug", ["main", "assets", "lp", "Python", "unknown-course"]
)
def test_delete_landing_rejects_main_invalid_and_unknown(landing_root, slug):
    """Главный, зарезервированный, невалидный и неизвестный слаг — отказ."""
    create_landing("python-course", "Курс", "course")

    with pytest.raises(ValueError):
        delete_landing(slug)

    assert (landing_root / "python-course").is_dir()


def test_delete_landing_keeps_directory_without_meta(landing_root):
    """Каталог без читаемой меты не считается лендингом и не удаляется."""
    landing_root.mkdir(parents=True)
    (landing_root / "manual-course").mkdir()

    with pytest.raises(ValueError):
        delete_landing("manual-course")

    assert (landing_root / "manual-course").is_dir()


def test_rename_landing_moves_catalog_and_updates_meta(landing_root):
    """Переименование переносит все файлы и обновляет `slug` в мете."""
    created = create_landing(
        "python-course", "Курс Python", "course", draft_html="<p>черновик</p>"
    )
    storage = LandingStorage(landing_root, "python-course")
    storage.publish()
    storage.save_draft("<p>вторая</p>")
    storage.publish()

    renamed = rename_landing("python-course", "python-pro")

    old = LandingStorage(landing_root, "python-course")
    new = LandingStorage(landing_root, "python-pro")
    assert not old.landing_dir.exists()
    assert new.draft_path.read_text(encoding="utf-8") == "<p>вторая</p>"
    assert new.index_path.is_file()
    assert new.prev_path.is_file()
    assert renamed.slug == "python-pro"
    assert renamed.title == created.title
    assert renamed.template == created.template
    assert renamed.created_at == created.created_at
    raw = json.loads(new.meta_path.read_text(encoding="utf-8"))
    assert raw == {
        "slug": "python-pro",
        "title": "Курс Python",
        "template": "course",
        "created_at": created.created_at.isoformat(),
    }


def test_rename_landing_rejects_same_and_taken_slug(landing_root):
    """Тот же слаг и занятый каталог — ошибки, диск не меняется."""
    create_landing("python-course", "Курс Python", "course")
    create_landing("other-course", "Другой курс", "course")
    before = (landing_root / "python-course" / "meta.json").read_text(
        encoding="utf-8"
    )

    with pytest.raises(ValueError, match=ERROR_SLUG_UNCHANGED):
        rename_landing("python-course", "python-course")
    with pytest.raises(ValueError, match=ERROR_SLUG_TAKEN):
        rename_landing("python-course", "other-course")

    assert (landing_root / "python-course" / "meta.json").read_text(
        encoding="utf-8"
    ) == before
    assert (landing_root / "other-course").is_dir()


def test_rename_landing_catches_race_without_overwriting(landing_root, monkeypatch):
    """Каталог, появившийся между проверкой и переносом, не перезаписывается."""
    create_landing("python-course", "Курс Python", "course")
    race_dir = landing_root / "python-pro"
    race_dir.mkdir()
    (race_dir / "meta.json").write_text("чужое", encoding="utf-8")

    # Имитируем гонку на самом перемещении: целевой каталог появился после
    # проверки, и `os.rename` сигналит о занятом имени.
    def fail_rename(*args, **kwargs):
        raise FileExistsError(str(race_dir))

    monkeypatch.setattr("app.landing.services.storage.os.rename", fail_rename)

    with pytest.raises(ValueError, match=ERROR_SLUG_TAKEN):
        rename_landing("python-course", "python-pro")

    assert (race_dir / "meta.json").read_text(encoding="utf-8") == "чужое"
    assert (landing_root / "python-course").is_dir()


def test_rename_landing_does_not_replace_empty_target(landing_root):
    """Пустой целевой каталог резервируется атомарно и не заменяется переносом.

    Именно этот случай опасен для `os.rename`: параллельное создание могло
    успеть сделать `mkdir`, но ещё не записать `meta.json`. Резерв через
    `mkdir(exist_ok=False)` не даёт переносу заменить чужой пустой каталог.
    """
    create_landing("python-course", "Курс Python", "course")
    empty_target = landing_root / "python-pro"
    empty_target.mkdir()

    with pytest.raises(ValueError, match=ERROR_SLUG_TAKEN):
        rename_landing("python-course", "python-pro")

    assert empty_target.is_dir()
    assert list(empty_target.iterdir()) == []
    assert (landing_root / "python-course").is_dir()


def test_rename_landing_cleans_reserved_dir_when_move_fails(
    landing_root, monkeypatch
):
    """Сбой переноса убирает пустой резерв и оставляет исходный каталог."""
    create_landing("python-course", "Курс Python", "course")

    def fail_rename(*args, **kwargs):
        raise OSError("диск недоступен")

    monkeypatch.setattr("app.landing.services.storage.os.rename", fail_rename)

    with pytest.raises(ValueError, match=ERROR_SLUG_TAKEN):
        rename_landing("python-course", "python-pro")

    assert not (landing_root / "python-pro").exists()
    assert (landing_root / "python-course").is_dir()


@pytest.mark.parametrize("new_slug", ["main", "assets", "lp", "Python", "ab"])
def test_rename_landing_rejects_invalid_new_slug(landing_root, new_slug):
    """Новый слаг проверяется теми же правилами, что при создании."""
    create_landing("python-course", "Курс Python", "course")

    with pytest.raises(ValueError):
        rename_landing("python-course", new_slug)

    assert (landing_root / "python-course").is_dir()


# --------------------------------------------------------------------------
# Конфигурация
# --------------------------------------------------------------------------

def test_settings_default_landing_root(monkeypatch):
    """По умолчанию лендинг лежит в `./landing` (если переменная не задана).

    `_env_file=None` отключает .env, но не реальное окружение: conftest
    задаёт LANDING_ROOT для герметичности прогона, здесь его снимаем.
    """
    monkeypatch.delenv("LANDING_ROOT", raising=False)
    assert Settings(_env_file=None).landing_root == "./landing"


def test_env_overrides_landing_root(monkeypatch):
    """`LANDING_ROOT` из окружения переопределяет каталог."""
    monkeypatch.setenv("LANDING_ROOT", "/data/landing")
    assert Settings(_env_file=None).landing_root == "/data/landing"
