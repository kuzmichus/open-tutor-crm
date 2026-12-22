"""Тесты редактора лендинга: доступ, загрузка, сохранение и вендоринг.

Редактор — автономная страница GrapesJS: из `draft.html` в неё попадают
только тело (без скриптов) и первый `<style>`, а сохранение снова собирает
полный документ, сохраняет `<title>` и служебные `<meta>`, идемпотентно
гарантирует теги `/static/landing-effects.js` и `/static/landing-auth.js`.

Публичная отдача и страница управления живут в соседних файлах
(`test_landing_public.py`, `test_landing_page.py`).
"""

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from app.config import settings
from app.landing.services.draft_render import (
    AUTH_SCRIPT,
    EFFECTS_SCRIPT,
    build_document,
    css_for_editor,
    default_title,
    ensure_runtime_scripts,
    extract_body,
    extract_first_style,
    extract_meta_description,
    extract_meta_robots,
    extract_title,
    render_draft_document,
    strip_scripts,
)
from app.landing.services.storage import LandingStorage, create_landing

PASSWORD = "Секретный-Пароль-1"
EMAIL = "landing-editor@example.com"

VENDOR_DIR = Path(__file__).resolve().parents[1] / "app" / "static" / "dist" / "grapesjs"


@pytest.fixture()
def landing_root(tmp_path, monkeypatch):
    """Изолированный каталог лендинга на время теста."""
    root = tmp_path / "landing"
    monkeypatch.setattr(settings, "landing_root", str(root))
    return root


@pytest.fixture()
def single_mode(monkeypatch):
    """Включает сингл-режим: фича лендинга доступна."""
    monkeypatch.setattr(settings, "single_mode", True)


def _login(client, email=EMAIL):
    return client.post(
        "/tutor/login",
        data={"email": email, "password": PASSWORD},
        follow_redirects=False,
    )


@pytest.fixture()
def owner(client, tutor_factory, landing_root, single_mode):
    """Репетитор с заполненным профилем, вошедший в клиент."""
    tutor_id = tutor_factory(
        name="Анна Иванова",
        email=EMAIL,
        password=PASSWORD,
        subject="математике",
        about="Готовлю к экзаменам и объясняю сложное простыми словами.",
        experience="8 лет",
        hourly_rate=Decimal("1200"),
        phone="+7 (999) 123-45-67",
    )
    _login(client)
    return tutor_id


def _draft_payload(response):
    """Достаёт JSON черновика из `<script id="landing-draft">`."""
    match = re.search(
        r'<script type="application/json" id="landing-draft">(.*?)</script>',
        response.text,
        re.DOTALL,
    )
    assert match is not None, "JSON черновика не найден в странице редактора"
    return json.loads(match.group(1))


# --------------------------------------------------------------------------
# Доступ
# --------------------------------------------------------------------------


def test_editor_requires_login(client, landing_root, single_mode):
    """Без сессии редактор ведёт на вход."""
    response = client.get("/tutor/landing/editor", follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == "/tutor/login"
    assert not (landing_root / "main" / "draft.html").exists()


def test_editor_is_not_found_in_multi_mode(client, tutor_factory, landing_root):
    """В мульти-режиме редактор и сохранение отвечают 404."""
    tutor_factory(email=EMAIL, password=PASSWORD)
    _login(client)

    assert client.get("/tutor/landing/editor").status_code == 404
    response = client.post(
        "/tutor/landing/draft",
        json={"html": "<div>Новый</div>", "css": ".x{color:red}"},
    )
    assert response.status_code == 404
    assert not (landing_root / "main" / "draft.html").exists()


# --------------------------------------------------------------------------
# Загрузка черновика
# --------------------------------------------------------------------------


def test_editor_creates_missing_draft(client, owner, landing_root):
    """Черновика нет — редактор создаёт его из шаблона профиля."""
    response = client.get("/tutor/landing/editor")

    assert response.status_code == 200
    draft = (landing_root / "main" / "draft.html").read_text(encoding="utf-8")
    assert "Анна Иванова" in draft
    assert "hero__title" in draft
    assert response.headers["cache-control"] == "no-store"


def test_editor_page_is_standalone(client, owner):
    """Редактор — автономный документ с локальным GrapesJS и русским UI."""
    page = client.get("/tutor/landing/editor").text

    assert "<!doctype html>" in page
    assert 'id="gjs"' in page
    assert "/static/dist/grapesjs/grapes.min.css" in page
    assert "/static/dist/grapesjs/grapes.min.js" in page
    assert "/static/dist/grapesjs/i18n-ru.js" in page
    assert "Сохранить" in page
    assert "Предпросмотр" in page
    assert "Назад к управлению" in page
    assert "locale: 'ru'" in page
    assert "localeFallback: 'en'" in page
    assert "storageManager" in page
    assert "type: 'none'" in page
    # Иконки панелей — локальный Font Awesome, автоподключение из ядра
    # отключено: иначе GrapesJS сам вставит ссылку на cdnjs.
    assert "/static/dist/grapesjs/font-awesome/css/font-awesome.min.css" in page
    assert "cssIcons: ''" in page
    # Телеметрия GrapesJS шлёт POST на app.grapesjs.com — она выключена.
    assert "telemetry: false" in page

    assert "/static/styles.css" not in page
    assert 'class="sidebar' not in page
    assert "unpkg.com" not in page
    assert "cdn." not in page
    assert "cdnjs.cloudflare.com" not in page
    assert "app.grapesjs.com" not in page
    # Скрипт подмены входов не подключается в канвасе: репетитор видит
    # исходные кнопки «Вход…».
    assert "/static/landing-auth.js" not in page


def _assert_code_modal_markup(page):
    """Разметка собственной модалки правки кода и её ARIA-связи."""
    assert 'id="code-modal"' in page
    assert 'role="dialog"' in page
    assert 'aria-modal="true"' in page
    assert ">Код</h2>" in page

    # Вкладки связаны с панелями через aria-controls/aria-labelledby,
    # по умолчанию активна HTML, панель CSS скрыта.
    html_tab = re.search(
        r'<button[^>]*id="code-tab-html"[^>]*>', page, re.DOTALL
    )
    css_tab = re.search(
        r'<button[^>]*id="code-tab-css"[^>]*>', page, re.DOTALL
    )
    assert html_tab is not None and css_tab is not None
    assert 'role="tab"' in html_tab.group(0)
    assert 'role="tab"' in css_tab.group(0)
    assert 'aria-selected="true"' in html_tab.group(0)
    assert 'aria-selected="false"' in css_tab.group(0)
    assert 'aria-controls="code-panel-html"' in html_tab.group(0)
    assert 'aria-controls="code-panel-css"' in css_tab.group(0)
    assert ">HTML</button>" in page
    assert ">CSS</button>" in page

    html_panel = re.search(
        r'<div[^>]*id="code-panel-html"[^>]*>', page, re.DOTALL
    )
    css_panel = re.search(
        r'<div[^>]*id="code-panel-css"[^>]*>', page, re.DOTALL
    )
    assert html_panel is not None and css_panel is not None
    assert 'role="tabpanel"' in html_panel.group(0)
    assert 'role="tabpanel"' in css_panel.group(0)
    assert 'aria-labelledby="code-tab-html"' in html_panel.group(0)
    assert 'aria-labelledby="code-tab-css"' in css_panel.group(0)
    assert "hidden" not in html_panel.group(0)
    assert re.search(r"\bhidden\b", css_panel.group(0))

    assert 'id="code-apply"' in page
    assert "Применить" in page
    assert 'id="code-close"' in page
    assert "Закрыть" in page

    # Стили модалки — в <style> автономной страницы, плоские BEM-селекторы.
    assert ".code-modal {" in page
    assert "&__" not in page
    assert "&--" not in page


def test_editor_page_has_code_edit_modal(client, owner):
    """Главный редактор отдаёт модалку правки HTML и CSS."""
    page = client.get("/tutor/landing/editor").text

    _assert_code_modal_markup(page)
    # Штатная кнопка панели перехватывается: в скрипте есть своя команда.
    assert "editor.Commands.add('export-template'" in page
    assert "editor.setComponents(html)" in page
    assert "editor.setStyle(css)" in page
    assert "Не удалось применить код" in page
    assert "Код применён — не забудьте сохранить" in page


def test_course_editor_page_has_code_edit_modal(client, owner, landing_root):
    """Курсовой редактор отдаёт ту же модалку правки кода."""
    create_landing("python-course", "Курс Python", "course")

    response = client.get(
        "/tutor/landing/editor", params={"slug": "python-course"}
    )

    assert response.status_code == 200
    _assert_code_modal_markup(response.text)
    assert "/tutor/landing/draft?slug=python-course" in response.text


def test_editor_canvas_fills_viewport_below_bar(client, owner):
    """Канвас занимает остаток вьюпорта, а не всю высоту окна.

    Ядро GrapesJS применяет опцию `height` инлайн-стилем на контейнер
    (`c.css('height', …)`) и по умолчанию подставляет `'900px'`. Инлайн
    перебивал правило `#gjs { height: calc(100vh - …) }`: канвас получал
    высоту окна целиком, документ вырастал на высоту панели и появлялся
    вертикальный скролл. Поэтому `height` в init пустой, а высота задаётся
    только в CSS — через общую переменную с панелью.
    """
    page = client.get("/tutor/landing/editor").text

    assert "--editor-bar-height: 56px" in page
    assert "height: var(--editor-bar-height)" in page
    assert "height: calc(100vh - var(--editor-bar-height))" in page
    # Пустая строка отключает инлайн-высоту из ядра.
    assert "height: ''" in page
    assert "height: '100%'" not in page
    assert "height: '900px'" not in page


def test_editor_payload_extracts_body_and_first_style(client, owner):
    """В редактор попадают тело без скриптов и только первый `<style>`."""
    payload = _draft_payload(client.get("/tutor/landing/editor"))

    assert "hero" in payload["body"]
    assert 'data-auth="student"' in payload["body"]
    assert "--accent" in payload["css"]
    assert ":root[data-theme=\"dark\"]" in payload["css"]
    assert "@media (min-width: 768px)" in payload["css"]
    # Сокращения с var() развёрнуты: CSSOM GrapesJS иначе терял бы их.
    assert "background-color: var(--bg)" in payload["css"]
    assert "border-bottom-color: var(--border)" in payload["css"]
    assert "border-top-left-radius: var(--radius)" in payload["css"]
    assert not re.search(r"background\s*:\s*var\(", payload["css"])
    assert "<script" not in payload["body"]
    assert "landing-auth.js" not in payload["body"]
    assert "landing-effects.js" not in payload["body"]


# --------------------------------------------------------------------------
# Сохранение
# --------------------------------------------------------------------------


def test_save_writes_full_document(client, owner, landing_root):
    """Сохранение меняет `draft.html`, добавляя шапку и тег скрипта."""
    response = client.post(
        "/tutor/landing/draft",
        json={"html": '<div class="x">Новый</div>', "css": ".x{color:red}"},
    )

    assert response.status_code == 200
    assert response.json()["message"] == "Сохранено"
    assert response.headers["cache-control"] == "no-store"

    draft = (landing_root / "main" / "draft.html").read_text(encoding="utf-8")
    assert '<div class="x">Новый</div>' in draft
    assert "<style>.x{color:red}</style>" in draft
    assert '<meta charset="utf-8">' in draft
    assert 'name="viewport"' in draft
    assert draft.count("landing-auth.js") == 1
    assert draft.count("landing-effects.js") == 1
    # Эффекты стоят раньше входов: тема должна ставиться до отрисовки.
    assert draft.index("landing-effects.js") < draft.index("landing-auth.js")


def test_save_keeps_existing_title(client, owner, landing_root):
    """`<title>` текущего черновика переживает сохранение тела."""
    storage = LandingStorage(landing_root)
    storage.save_draft(
        "<!doctype html><html><head><title>Свой заголовок</title></head>"
        "<body><p>Старое</p></body></html>"
    )

    client.post(
        "/tutor/landing/draft",
        json={"html": "<p>Новое</p>", "css": ""},
    )

    draft = storage.read_draft_html()
    assert "<title>Свой заголовок</title>" in draft
    assert "<p>Новое</p>" in draft
    assert "Старое" not in draft


def test_save_without_draft_uses_default_title(client, owner, landing_root):
    """Без черновика заголовок строится из имени репетитора."""
    client.post(
        "/tutor/landing/draft",
        json={"html": "<p>Новое</p>", "css": ""},
    )

    draft = (landing_root / "main" / "draft.html").read_text(encoding="utf-8")
    assert "<title>Анна Иванова — репетитор</title>" in draft


def test_save_is_idempotent_for_runtime_scripts(client, owner, landing_root):
    """Два сохранения и теги в HTML не создают дубли служебных скриптов."""
    client.post("/tutor/landing/draft", json={"html": "<p>Раз</p>", "css": ""})
    client.post("/tutor/landing/draft", json={"html": "<p>Два</p>", "css": ""})
    client.post(
        "/tutor/landing/draft",
        json={
            "html": f"<p>Три</p>{AUTH_SCRIPT}{EFFECTS_SCRIPT}",
            "css": "",
        },
    )

    draft = (landing_root / "main" / "draft.html").read_text(encoding="utf-8")
    assert draft.count("landing-auth.js") == 1
    assert draft.count("landing-effects.js") == 1


def test_invalid_payload_is_validation_error(client, owner):
    """Неверный JSON — 422 от FastAPI, а не 500."""
    response = client.post(
        "/tutor/landing/draft",
        json={"html": 123, "css": []},
    )
    assert response.status_code == 422


def test_round_trip_keeps_page_intact(client, owner, landing_root):
    """Открыл → ничего не менял → сохранил: страница не теряет содержимое."""
    client.post("/tutor/landing/reset")
    storage = LandingStorage(landing_root)
    before = storage.read_draft_html()

    payload = _draft_payload(client.get("/tutor/landing/editor"))
    response = client.post(
        "/tutor/landing/draft",
        json={"html": payload["body"], "css": payload["css"]},
    )
    assert response.status_code == 200

    after = storage.read_draft_html()
    assert "<title>Анна Иванова — репетитор по математике</title>" in after
    assert 'data-auth="student"' in after
    assert 'data-auth="parent"' in after
    assert 'data-auth="tutor"' in after
    # Аккордеон FAQ переживает разбор GrapesJS: нативные <details> живы.
    assert "<details class=\"faq__item\">" in after
    assert "Что если не понравится?" in after
    # Переключатель темы: кнопка и тёмные токены дошли до документа.
    assert "data-theme-toggle" in after
    assert ":root[data-theme=\"dark\"]" in after
    assert "@media (min-width: 768px)" in after
    assert "--accent" in after
    # После сохранения CSS пришёл из GrapesJS: сокращения раскрыты, но
    # значения с var() не потеряны.
    assert "background-color: var(--bg)" in after
    assert "border-bottom-color: var(--border)" in after
    assert "background: var(" not in after
    assert after.count("landing-auth.js") == 1
    assert after.count("landing-effects.js") == 1
    assert before is not None


def test_manage_page_links_to_editor(client, owner):
    """Кнопка «Редактировать» на странице управления ведёт в редактор."""
    page = client.get("/tutor/landing").text

    assert 'href="/tutor/landing/editor"' in page
    assert "Редактировать" in page


# --------------------------------------------------------------------------
# Вендоринг
# --------------------------------------------------------------------------


def test_grapesjs_is_vendored_locally():
    """GrapesJS и русская локаль лежат локально и не пустые."""
    for name in ("grapes.min.js", "grapes.min.css", "i18n-ru.js", "LICENSE"):
        path = VENDOR_DIR / name
        assert path.is_file(), name
        assert path.stat().st_size > 0, name

    locale = (VENDOR_DIR / "i18n-ru.js").read_text(encoding="utf-8")
    assert "window.grapesjsI18nRu" in locale
    for section in (
        "assetManager",
        "blockManager",
        "deviceManager",
        "panels",
        "selectorManager",
        "styleManager",
        "traitManager",
        "domComponents",
    ):
        assert section in locale, section
    assert re.search(r"[А-Яа-яЁё]", locale)


def test_font_awesome_is_vendored_locally():
    """Иконки панелей GrapesJS лежат локально и ссылаются только на себя.

    Ядро рисует панели классами Font Awesome (`fa fa-cog`, `fa fa-eye`), и
    без набора иконки пропадают. Набор не должен тянуть шрифт с CDN: адреса
    внутри `font-awesome.min.css` относительные и указывают на локальный
    каталог `fonts/`.
    """
    css_path = VENDOR_DIR / "font-awesome" / "css" / "font-awesome.min.css"
    assert css_path.is_file()
    assert css_path.stat().st_size > 0

    css = css_path.read_text(encoding="utf-8")
    assert "Font Awesome 4.7.0" in css
    # Все адреса шрифтов — относительные: CDN и абсолютные URL недопустимы.
    for url in re.findall(r"url\(([^)]*)\)", css):
        assert url.strip("'\"").startswith("../fonts/"), url

    for name in ("fontawesome-webfont.woff2", "fontawesome-webfont.woff"):
        font = VENDOR_DIR / "font-awesome" / "fonts" / name
        assert font.is_file(), name
        assert font.stat().st_size > 0, name


def test_editor_serves_font_awesome_and_no_cdn(client, owner):
    """Редактор отдаёт локальные файлы иконок; CDN в разметке не остаётся."""
    page = client.get("/tutor/landing/editor").text
    assert "/static/dist/grapesjs/font-awesome/css/font-awesome.min.css" in page

    for path in (
        "/static/dist/grapesjs/font-awesome/css/font-awesome.min.css",
        "/static/dist/grapesjs/font-awesome/fonts/fontawesome-webfont.woff2",
    ):
        response = client.get(path)
        assert response.status_code == 200, path
        assert response.content, path


def test_locale_translates_style_manager_properties():
    """Подписи свойств Style Manager переведены, а не остаются английскими.

    GrapesJS берёт их из `styleManager.properties.<id>`; без ключей он
    показывает подпись, собранную из имени свойства (`Display`, `Flex
    direction`, `Background color`).
    """
    locale = (VENDOR_DIR / "i18n-ru.js").read_text(encoding="utf-8")
    expected = {
        "display": "Отображение",
        "flex-direction": "Направление",
        "width": "Ширина",
        "padding": "Отступы внутри",
        "font-family": "Шрифт",
        "text-align": "Выравнивание текста",
        "background-color": "Цвет фона",
        "border-radius": "Скругление",
        "opacity": "Прозрачность",
    }
    for prop, label in expected.items():
        assert re.search(
            rf"['\"]?{re.escape(prop)}['\"]?\s*:\s*['\"]{re.escape(label)}['\"]",
            locale,
        ), prop


# --------------------------------------------------------------------------
# Unit-тесты сборки и разбора документа
# --------------------------------------------------------------------------


def test_extract_body_handles_attributes_and_missing_body():
    assert extract_body('<html><body class="page">тело</body></html>') == "тело"
    assert extract_body("<html><head></head></html>") == ""


def test_extract_first_style_returns_only_first_block():
    document = "<style>.a{color:red}</style><style>.b{color:blue}</style>"
    assert extract_first_style(document) == ".a{color:red}"
    assert extract_first_style("<html></html>") == ""


def test_extract_title_strips_and_ignores_empty():
    assert extract_title("<title>  Заголовок  </title>") == "Заголовок"
    assert extract_title("<title>   </title>") is None
    assert extract_title("<html></html>") is None


def test_strip_scripts_removes_inline_and_external_tags():
    fragment = (
        "<p>До</p><script>alert(1)</script>"
        '<script src="/static/landing-effects.js"></script>'
        '<script src="/static/landing-auth.js" defer></script>'
        '<script src="x.js" />'
        "<p>После</p>"
    )
    result = strip_scripts(fragment)

    assert "<script" not in result
    assert "alert(1)" not in result
    assert "landing-auth.js" not in result
    assert "landing-effects.js" not in result
    assert "<p>До</p>" in result
    assert "<p>После</p>" in result


def test_ensure_runtime_scripts_inserts_both_before_body_end():
    document = "<html><body><p>Текст</p></body></html>"
    result = ensure_runtime_scripts(document)

    assert result == (
        f"<html><body><p>Текст</p>{EFFECTS_SCRIPT}{AUTH_SCRIPT}</body></html>"
    )
    assert result.count("landing-auth.js") == 1
    assert result.count("landing-effects.js") == 1


def test_ensure_runtime_scripts_appends_without_body_end():
    result = ensure_runtime_scripts("<p>Фрагмент</p>")
    assert result == f"<p>Фрагмент</p>{EFFECTS_SCRIPT}{AUTH_SCRIPT}"


def test_ensure_runtime_scripts_does_not_duplicate():
    document = f"<html><body>{AUTH_SCRIPT}</body></html>"
    assert ensure_runtime_scripts(document) == f"<html><body>{AUTH_SCRIPT}{EFFECTS_SCRIPT}</body></html>"


def test_build_document_has_required_head_and_body():
    document = build_document(body="<p>Тело</p>", css=".x{color:red}", title="Заголовок")

    assert document.startswith("<!doctype html>")
    assert '<html lang="ru">' in document
    assert '<meta charset="utf-8">' in document
    assert 'name="viewport"' in document
    assert '<meta name="robots" content="index, follow">' in document
    assert 'name="description"' not in document
    assert "<title>Заголовок</title>" in document
    assert "<style>.x{color:red}</style>" in document
    assert "<body><p>Тело</p></body>" in document


def test_build_document_carries_description_and_robots():
    document = build_document(
        body="<p>Тело</p>",
        css="",
        title="Заголовок",
        description="Репетитор по математике",
        robots="index, follow",
    )

    assert '<meta name="description" content="Репетитор по математике">' in document
    assert '<meta name="robots" content="index, follow">' in document


def test_extract_meta_description_and_robots():
    document = (
        "<head><title>Заголовок</title>"
        '<meta name="description" content="Подготовка к экзаменам">'
        '<meta name="robots" content="index, follow"></head>'
    )
    assert extract_meta_description(document) == "Подготовка к экзаменам"
    assert extract_meta_robots(document) == "index, follow"
    assert extract_meta_description("<html></html>") is None
    # Нет тега robots — дефолт: страница публичная и должна индексироваться.
    assert extract_meta_robots("<html></html>") == "index, follow"


def test_render_draft_document_carries_meta():
    tutor = SimpleNamespace(name="Анна")
    existing = (
        "<html><head><title>Свой</title>"
        '<meta name="description" content="Описание страницы"></head>'
        "<body></body></html>"
    )
    document = render_draft_document(tutor, html="<p>Тело</p>", css="", existing_html=existing)

    assert '<meta name="description" content="Описание страницы">' in document
    assert '<meta name="robots" content="index, follow">' in document


def test_default_title_escapes_name():
    tutor = SimpleNamespace(name="Иван <Иванов> & Ко")
    title = default_title(tutor)

    assert title == "Иван &lt;Иванов&gt; &amp; Ко — репетитор"
    assert "<" not in title


def test_render_draft_document_uses_existing_title():
    tutor = SimpleNamespace(name="Анна")
    existing = "<html><head><title>Свой</title></head><body></body></html>"
    document = render_draft_document(tutor, html="<p>Тело</p>", css="", existing_html=existing)

    assert "<title>Свой</title>" in document
    assert document.count("landing-auth.js") == 1


def test_render_draft_document_unwraps_editor_body():
    """`editor.getHtml()` отдаёт `<body>…</body>`: вторая обёртка не нужна."""
    tutor = SimpleNamespace(name="Анна")
    document = render_draft_document(
        tutor,
        html='<body><div class="hero">Тело</div></body>',
        css="",
        existing_html=None,
    )

    assert '<body><div class="hero">Тело</div>' in document
    assert document.count("<body>") == 1
    assert document.count("</body>") == 1


def test_render_draft_document_falls_back_to_default_title():
    tutor = SimpleNamespace(name="Анна")
    document = render_draft_document(tutor, html="<p>Тело</p>", css="", existing_html=None)

    assert "<title>Анна — репетитор</title>" in document


# --------------------------------------------------------------------------
# CSS для редактора
# --------------------------------------------------------------------------


def test_css_for_editor_expands_background_with_var():
    """`background: var()` → `background-color` (CSSOM иначе теряет цвет)."""
    result = css_for_editor("body { background: var(--bg); color: var(--text); }")

    assert "background-color: var(--bg)" in result
    assert "background: var(" not in result
    assert "color: var(--text)" in result


def test_css_for_editor_expands_border_sides_with_var():
    """`border` с var() разворачивается во все стороны и части рамки."""
    result = css_for_editor(".card { border: 1px solid var(--border); }")

    assert "border: 1px" not in result
    for side in ("top", "right", "bottom", "left"):
        assert f"border-{side}-width: 1px" in result
        assert f"border-{side}-style: solid" in result
        assert f"border-{side}-color: var(--border)" in result


def test_css_for_editor_expands_single_border_side():
    result = css_for_editor(".header { border-bottom: 1px solid var(--border); }")

    assert "border-bottom-width: 1px" in result
    assert "border-bottom-color: var(--border)" in result
    assert "border-top-width" not in result


def test_css_for_editor_expands_radius_and_box_shorthands():
    result = css_for_editor(".x { border-radius: var(--radius); padding: 0 var(--gap); }")

    for corner in ("top-left", "top-right", "bottom-right", "bottom-left"):
        assert f"border-{corner}-radius: var(--radius)" in result
    assert "padding-top: 0" in result
    assert "padding-right: var(--gap)" in result
    assert "padding-left: var(--gap)" in result


def test_css_for_editor_keeps_plain_shorthands_and_comments():
    css = (
        "/* комментарий */\n"
        ".x { border: 1px solid #000; border-radius: 8px; "
        "background: #fff url(x.png); }"
    )
    assert css_for_editor(css) == css


def test_css_for_editor_processes_media_queries():
    result = css_for_editor(
        "@media (max-width: 640px) { .cta { background: var(--accent-dark); } }"
    )

    assert "background-color: var(--accent-dark)" in result
    assert "@media (max-width: 640px)" in result


def test_css_for_editor_is_idempotent():
    css = (
        "body { background: var(--bg); }"
        ".x { border: 1px solid var(--border); border-radius: var(--r); }"
    )
    once = css_for_editor(css)

    assert css_for_editor(once) == once
    assert once.count("var(--bg)") == 1


# --------------------------------------------------------------------------
# Браузерный сценарий правки кода
# --------------------------------------------------------------------------


def _find_node_playwright() -> tuple[str, str] | None:
    """Ищет Node.js и установленный модуль Playwright.

    В CI браузерный рантайм может отсутствовать, поэтому тест с браузером
    пропускается, если Playwright не установлен. В окружении агента модуль
    лежит в `/opt/web-test/node_modules/playwright`.
    """
    node = shutil.which("node")
    if not node:
        return None
    candidates = [
        os.environ.get("PLAYWRIGHT_NODE_MODULE"),
        "/opt/web-test/node_modules/playwright",
        "playwright",
    ]
    for candidate in candidates:
        if not candidate:
            continue
        check = subprocess.run(
            [node, "-e", f"require({json.dumps(candidate)})"],
            capture_output=True,
            text=True,
        )
        if check.returncode == 0:
            return node, candidate
    return None


def _free_port() -> int:
    """Свободный локальный порт для временного стенда браузерного теста."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _wait_health(url: str, process: subprocess.Popen) -> None:
    """Ждёт готовности временного сервера и падает, если он завершился."""
    deadline = time.monotonic() + 15
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        if process.poll() is not None:
            output = process.stdout.read() if process.stdout else ""
            raise AssertionError(f"Временный сервер завершился: {output}")
        try:
            with urllib.request.urlopen(url, timeout=1) as response:
                if response.status == 200:
                    return
        except Exception as exc:  # noqa: BLE001 — ждём, пока сервер поднимется
            last_error = exc
        time.sleep(0.2)
    raise AssertionError(f"Сервер не ответил на {url}: {last_error}")


_BROWSER_CODE_EDIT_JS = r"""
const fs = require('fs');
const path = require('path');
const { chromium } = require(__PLAYWRIGHT_MODULE__);
const BASE_URL = __BASE_URL__;
const EMAIL = __EMAIL__;
const PASSWORD = __PASSWORD__;
const DRAFT_PATH = path.join(__LANDING_ROOT__, 'main', 'draft.html');

function assert(condition, message) {
  if (!condition) {
    throw new Error(message);
  }
}

(async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await page.goto(`${BASE_URL}/tutor/login`);
    await page.fill('#login-email', EMAIL);
    await page.fill('#login-password', PASSWORD);
    await page.click('button[type="submit"]');
    await page.waitForLoadState('networkidle');

    async function openEditor() {
      await page.goto(`${BASE_URL}/tutor/landing/editor`);
      await page.waitForSelector('#gjs iframe');
      await page.waitForTimeout(700);
    }

    async function openCode() {
      await page.click('.gjs-pn-options .fa-code');
      await page.waitForSelector('#code-modal:not([hidden])');
      await page.waitForSelector('#code-editor-html .CodeMirror');
      await page.waitForSelector('#code-editor-css .CodeMirror', {
        state: 'attached'
      });
      await page.waitForTimeout(150);
    }

    function modalOpen() {
      return page.evaluate(() => !document.getElementById('code-modal').hidden);
    }

    function codeValue(panel) {
      return page.evaluate(
        (selector) => document.querySelector(selector + ' .CodeMirror')
          .CodeMirror.getValue(),
        panel
      );
    }

    async function setCode(panel, value) {
      await page.evaluate(
        (payload) => {
          document.querySelector(payload.selector + ' .CodeMirror')
            .CodeMirror.setValue(payload.value);
        },
        { selector: panel, value }
      );
    }

    function canvasHas(id) {
      return page.evaluate((elementId) => {
        const doc = document.querySelector('#gjs iframe').contentDocument;
        return !!doc.getElementById(elementId);
      }, id);
    }

    function canvasColor(selector) {
      return page.evaluate((cssSelector) => {
        const doc = document.querySelector('#gjs iframe').contentDocument;
        const element = doc.querySelector(cssSelector);
        return element ? getComputedStyle(element).color : '';
      }, selector);
    }

    async function statusText() {
      return (await page.locator('#landing-status').textContent()).trim();
    }

    async function closeCode() {
      await page.click('#code-close');
      await page.waitForFunction(
      () => document.getElementById('code-modal').hidden
    );
    }

    await openEditor();
    const draftBefore = fs.readFileSync(DRAFT_PATH, 'utf8');

    // 1. Штатная кнопка «Показать код» открывает собственную модалку.
    await openCode();
    assert(await modalOpen(), 'Собственная модалка не открылась');
    assert(
      await page.evaluate(() => !document.querySelector('.gjs-export-dl')),
      'Открылась штатная read-only модалка GrapesJS'
    );
    assert(await page.isVisible('#code-panel-html'), 'Вкладка HTML не видна');
    assert(
      !(await page.isVisible('#code-panel-css')),
      'Неактивная вкладка CSS не скрыта'
    );
    const initialHtml = await codeValue('#code-editor-html');
    const initialCss = await codeValue('#code-editor-css');
    assert(!initialHtml.includes('<body'), 'В HTML попала обёртка <body>');
    assert(!initialCss.includes('#wrapper'), 'В CSS остался селектор #wrapper');
    const readOnly = await page.evaluate(() => {
      const editor = document.querySelector('#code-editor-html .CodeMirror')
        .CodeMirror;
      return editor.getOption('readOnly');
    });
    assert(readOnly !== true, 'Поле HTML доступно только для чтения');

    // 2. Вкладки не теряют правки, обе заполнены при открытии.
    await setCode(
      '#code-editor-html',
      '<section id="code-test"><h2 class="code-test-title">Код из модалки</h2></section>'
    );
    await setCode(
      '#code-editor-css',
      '#code-test { padding: 12px; }\n.code-test-title { color: rgb(1, 2, 3); }'
    );
    await page.click('#code-tab-css');
    await page.waitForTimeout(120);
    assert(await page.isVisible('#code-panel-css'), 'Панель CSS не открылась');
    assert(
      !(await page.isVisible('#code-panel-html')),
      'Панель HTML не скрылась'
    );
    assert(
      (await codeValue('#code-editor-css')).includes('#code-test'),
      'Правка CSS потерялась при переключении вкладок'
    );
    await page.click('#code-tab-html');
    assert(
      (await codeValue('#code-editor-html')).includes('code-test'),
      'Правка HTML потерялась при переключении вкладок'
    );

    // 3. Отмена подтверждения оставляет модалку и код, канвас не меняется.
    page.once('dialog', (dialog) => dialog.dismiss());
    await page.click('#code-apply');
    await page.waitForTimeout(250);
    assert(await modalOpen(), 'Отмена подтверждения закрыла модалку');
    assert(
      (await codeValue('#code-editor-html')).includes('code-test'),
      'Отмена подтверждения потеряла код в поле'
    );
    assert(!(await canvasHas('code-test')), 'Канвас изменился при отмене');
    assert((await statusText()) === '', 'Статус изменился при отмене');

    // 4. Подтверждение применяет обе вкладки к канвасу.
    page.once('dialog', (dialog) => dialog.accept());
    await page.click('#code-apply');
    await page.waitForFunction(
      () => document.getElementById('code-modal').hidden
    );
    await page.waitForTimeout(500);
    assert(await canvasHas('code-test'), 'HTML не применён к канвасу');
    assert(
      (await canvasColor('.code-test-title')) === 'rgb(1, 2, 3)',
      'CSS не применён к канвасу'
    );
    assert(
      (await statusText()) === 'Код применён — не забудьте сохранить',
      'Неверный статус после применения'
    );
    const editorState = await page.evaluate(() => {
      const editor = window.grapesjs.editors[0];
      return {
        html: editor.getHtml(),
        css: editor.getCss({ avoidProtected: true })
          .replace(/#wrapper\b/g, 'body')
      };
    });
    assert(editorState.html.includes('code-test'), 'editor.getHtml без правки');
    assert(editorState.css.includes('#code-test'), 'editorCss без правки');
    assert(
      fs.readFileSync(DRAFT_PATH, 'utf8') === draftBefore,
      'Применение кода записало черновик на диск'
    );

    // 5. Повторное открытие показывает применённый код.
    await openCode();
    assert(
      (await codeValue('#code-editor-html')).includes('code-test'),
      'Вкладка HTML не показывает применённый код'
    );
    assert(
      (await codeValue('#code-editor-css')).includes('#code-test'),
      'Вкладка CSS не показывает применённый код'
    );

    // 6. Закрытие без «Применить» отбрасывает правки (кнопка и Escape).
    await setCode('#code-editor-html', '<p id="discard-test">Отбросить</p>');
    await closeCode();
    await openCode();
    assert(
      !(await codeValue('#code-editor-html')).includes('discard-test'),
      'Правка не отброшена после кнопки «Закрыть»'
    );
    await setCode('#code-editor-html', '<p id="escape-test">Escape</p>');
    await page.keyboard.press('Escape');
    await page.waitForFunction(
      () => document.getElementById('code-modal').hidden
    );
    await openCode();
    assert(
      !(await codeValue('#code-editor-html')).includes('escape-test'),
      'Правка не отброшена после Escape'
    );

    // 7. Клик по подложке модалку не закрывает.
    await page.mouse.click(4, 4);
    await page.waitForTimeout(150);
    assert(await modalOpen(), 'Клик по подложке закрыл модалку');

    // 8. Ошибка применения: статус, открытая модалка, откат канваса.
    // Перед ошибкой заводим то, чего нет в экспорте для сохранения:
    // CSS-правило ещё не вставленного селектора и служебное свойство
    // модели компонента. Откат через getHtml()/editorCss() их потерял бы.
    const seeded = await page.evaluate(() => {
      const editor = window.grapesjs.editors[0];
      editor.addStyle('.unused-rule { color: rgb(9, 9, 9); }');
      editor.addComponents({
        tagName: 'div',
        attributes: { id: 'keep-component' },
        name: 'Хранимое имя'
      });
      return {
        css: editor.getCss({ avoidProtected: true, keepUnusedStyles: true }),
        project: JSON.stringify(editor.getProjectData())
      };
    });
    assert(
      seeded.css.includes('.unused-rule'),
      'Правило неиспользуемого селектора не создано'
    );
    assert(
      seeded.project.includes('Хранимое имя'),
      'Свойство модели компонента не попало в данные проекта'
    );
    const exportedBeforeError = await page.evaluate(() =>
      window.grapesjs.editors[0].getCss({ avoidProtected: true })
    );
    assert(
      !exportedBeforeError.includes('.unused-rule'),
      'Неиспользуемое правило попало в экспорт — проверка отката бессмысленна'
    );
    await setCode(
      '#code-editor-html',
      '<section id="error-test">Ошибка</section>'
    );
    await page.evaluate(() => {
      const editor = window.grapesjs.editors[0];
      const original = editor.setStyle;
      editor.setStyle = function () {
        editor.setStyle = original;
        throw new Error('boom');
      };
    });
    page.once('dialog', (dialog) => dialog.accept());
    await page.click('#code-apply');
    await page.waitForTimeout(500);
    assert(await modalOpen(), 'Ошибка применения закрыла модалку');
    assert(
      (await statusText()) === 'Не удалось применить код',
      'Неверный статус ошибки применения'
    );
    assert(!(await canvasHas('error-test')), 'Канвас не откатился после ошибки');
    assert(
      await canvasHas('code-test'),
      'После отката потерян прежний канвас'
    );
    // Откат обязан вернуть не только видимую вёрстку, но и то, чего нет
    // в экспорте: правило неиспользуемого селектора и свойство модели.
    const preserved = await page.evaluate(() => {
      const editor = window.grapesjs.editors[0];
      return {
        css: editor.getCss({ avoidProtected: true, keepUnusedStyles: true }),
        project: JSON.stringify(editor.getProjectData())
      };
    });
    assert(
      preserved.css.includes('.unused-rule'),
      'Откат потерял CSS-правило неиспользуемого селектора'
    );
    assert(
      preserved.project.includes('Хранимое имя'),
      'Откат потерял служебное свойство модели компонента'
    );
    await closeCode();

    // 9. «Сохранить» пишет применённый код в draft.html.
    await Promise.all([
      page.waitForResponse(
        (response) =>
          response.url().includes('/tutor/landing/draft') &&
          response.request().method() === 'POST'
      ),
      page.click('#landing-save')
    ]);
    await page.waitForTimeout(350);
    const saved = fs.readFileSync(DRAFT_PATH, 'utf8');
    assert(saved.includes('code-test'), 'Сохранённый draft.html без HTML');
    assert(saved.includes('#code-test'), 'Сохранённый draft.html без CSS');

    // 10. Перезагрузка редактора восстанавливает канвас и содержимое вкладок.
    await openEditor();
    assert(
      await canvasHas('code-test'),
      'После перезагрузки на канвасе нет применённого HTML'
    );
    assert(
      (await canvasColor('.code-test-title')) === 'rgb(1, 2, 3)',
      'После перезагрузки на канвасе нет применённого CSS'
    );
    await openCode();
    assert(
      (await codeValue('#code-editor-html')).includes('code-test'),
      'После перезагрузки вкладка HTML не показывает сохранённый код'
    );
    assert(
      (await codeValue('#code-editor-css')).includes('#code-test'),
      'После перезагрузки вкладка CSS не показывает сохранённый код'
    );

    console.log(JSON.stringify({ ok: true }));
  } finally {
    await browser.close();
  }
})().catch((error) => {
  console.error(error && error.stack ? error.stack : error);
  process.exit(1);
});
"""


def test_editor_browser_code_edit(tmp_path):
    """Браузерный сценарий правки HTML и CSS через «Показать код».

    Проверяет открытие собственной модалки вместо штатной read-only,
    применение обеих вкладок, отмену подтверждения, любой ввод, закрытие
    кнопкой и Escape, отсутствие закрытия по подложке, откат канваса при
    ошибке, сохранение в `draft.html` и восстановление после перезагрузки.
    """
    playwright = _find_node_playwright()
    if playwright is None:
        pytest.skip("Node.js Playwright недоступен — браузерный тест пропущен")
    node, playwright_module = playwright

    repo_root = Path(__file__).resolve().parents[1]
    landing_root = tmp_path / "landing"
    env = os.environ.copy()
    env.update(
        {
            "DATABASE_URL": f"sqlite:///{tmp_path / 'browser.db'}",
            "LANDING_ROOT": str(landing_root),
            "SINGLE_MODE": "true",
            "TZ": "Europe/Ulyanovsk",
            "SMTP_HOST": "",
            "SMTP_REPLY_TO": "",
            "GOOGLE_CLIENT_ID": "",
            "GOOGLE_CLIENT_SECRET": "",
        }
    )
    if Path("/opt/ms-playwright").exists():
        env.setdefault("PLAYWRIGHT_BROWSERS_PATH", "/opt/ms-playwright")

    seed = (
        "import app.models\n"
        "from decimal import Decimal\n"
        "from app.database import Base, SessionLocal, engine\n"
        "from app.tutor.models.tutor import Tutor\n"
        "from app.tutor.services.password_hasher import PasswordHasher\n"
        "Base.metadata.create_all(bind=engine)\n"
        "with SessionLocal() as session:\n"
        f"    session.add(Tutor(name='Анна Иванова', email={EMAIL!r}, "
        f"password_hash=PasswordHasher().hash({PASSWORD!r}), "
        "timezone='UTC', subject='математике', about='Готовлю к экзаменам.', "
        "experience='8 лет', hourly_rate=Decimal('1200'), "
        "phone='+7 (999) 123-45-67'))\n"
        "    session.commit()\n"
    )
    seeded = subprocess.run(
        [sys.executable, "-c", seed],
        cwd=repo_root,
        env=env,
        capture_output=True,
        text=True,
    )
    assert seeded.returncode == 0, seeded.stderr

    port = _free_port()
    base_url = f"http://127.0.0.1:{port}"
    server = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        cwd=repo_root,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        _wait_health(f"{base_url}/health", server)
        script = tmp_path / "browser_code_edit.js"
        script.write_text(
            _BROWSER_CODE_EDIT_JS
            .replace("__PLAYWRIGHT_MODULE__", json.dumps(playwright_module))
            .replace("__BASE_URL__", json.dumps(base_url))
            .replace("__EMAIL__", json.dumps(EMAIL))
            .replace("__PASSWORD__", json.dumps(PASSWORD))
            .replace("__LANDING_ROOT__", json.dumps(str(landing_root))),
            encoding="utf-8",
        )
        run = subprocess.run(
            [node, str(script)],
            cwd=repo_root,
            env=env,
            capture_output=True,
            text=True,
            timeout=180,
        )
        assert run.returncode == 0, (
            f"Браузерный сценарий упал:\n{run.stdout}\n{run.stderr}"
        )
    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait()
