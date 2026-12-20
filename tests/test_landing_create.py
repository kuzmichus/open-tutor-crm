"""Тесты реестра шаблонов, формы и создания курсового лендинга.

Проверяются: закрытый реестр шаблонов, готовые шаблоны `course` и
`marathon` (валидная разметка, секции, дизайн-система, CTA, экранирование
названия, структурная различимость, круглый трип редактора), валидация
названия и слага (формат, резерв, занятость), неизвестный шаблон,
успешное создание с черновиком, `HX-Redirect` для htmx и 303 без JS,
ошибка рендера без файлов на диске, плашка создания и границы доступа
(мульти-режим и сессия).
"""

import importlib
import re
from html.parser import HTMLParser

import pytest

from app.config import settings
from app.landing.services.storage import (
    ERROR_SLUG_TAKEN,
    LandingStorage,
    create_landing,
)
from app.landing.services.slug import (
    ERROR_SLUG_FORMAT,
    ERROR_SLUG_RESERVED,
    ERROR_TITLE_EMPTY,
    ERROR_TITLE_LONG,
)
from app.landing.services.template_registry import (
    DEFAULT_CREATE_TEMPLATE_ID,
    ERROR_TEMPLATE_UNKNOWN,
    get_template,
    is_available_template,
    render_template_draft,
    template_choices,
)

PASSWORD = "Секретный-Пароль-1"
EMAIL = "landing-create@example.com"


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


@pytest.fixture()
def owner(client, tutor_factory, landing_root, single_mode):
    """Репетитор, вошедший в клиент; возвращает его id."""
    tutor_id = tutor_factory(name="Анна Иванова", email=EMAIL, password=PASSWORD)
    client.post(
        "/tutor/login",
        data={"email": EMAIL, "password": PASSWORD},
        follow_redirects=False,
    )
    return tutor_id


def _create(client, data, headers=None):
    return client.post(
        "/tutor/landing",
        data=data,
        headers=headers or {},
        follow_redirects=False,
    )


# --------------------------------------------------------------------------
# Реестр шаблонов и готовые шаблоны
# --------------------------------------------------------------------------


def test_registry_has_only_selectable_course_and_marathon():
    """В селекте только course и marathon; default скрыт."""
    ids = [entry.id for entry in template_choices()]
    assert ids == ["course", "marathon"]
    assert [entry.label for entry in template_choices()] == [
        "Онлайн-курс",
        "Марафон",
    ]
    assert DEFAULT_CREATE_TEMPLATE_ID == "course"
    default = get_template("default")
    assert default is not None
    assert default.selectable is False
    assert is_available_template("default") is False
    assert is_available_template("unknown") is False


def test_registry_rejects_unknown_template():
    """Неизвестный id отклоняется и не рендерится."""
    assert get_template("unknown") is None
    with pytest.raises(ValueError, match="Неизвестный шаблон"):
        render_template_draft("unknown", title="Курс", tutor_id="t-1")


_VOID_TAGS = {
    "area",
    "base",
    "br",
    "col",
    "embed",
    "hr",
    "img",
    "input",
    "link",
    "meta",
    "param",
    "source",
    "track",
    "wbr",
}

COURSE_BLOCK_IDS = (
    "course-about",
    "course-program",
    "course-pricing",
    "course-teacher",
    "course-reviews",
)

# Обязательные секции шаблонов в требуемом порядке.
EXPECTED_SECTIONS = {
    "course": [
        "course-about",
        "course-program",
        "course-pricing",
        "course-teacher",
        "course-reviews",
        "faq",
        "signup",
    ],
    "marathon": [
        "course-about",
        "course-program",
        "course-teacher",
        "course-reviews",
        "course-pricing",
        "signup",
    ],
}

# Якоря шапки: только существующие секции конкретного шаблона.
EXPECTED_ANCHORS = {
    "course": {"#course-about", "#course-program", "#course-pricing", "#faq"},
    "marathon": {
        "#course-about",
        "#course-program",
        "#course-reviews",
        "#course-pricing",
    },
}


class _BalanceParser(HTMLParser):
    """HTMLParser с проверкой стека: ловит незакрытые и плохо вложенные теги."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[str] = []
        self.errors: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag not in _VOID_TAGS:
            self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        # Самозакрывающиеся SVG-элементы (<path .../>) стек не меняют.
        return

    def handle_endtag(self, tag):
        if tag in _VOID_TAGS:
            return
        if not self.stack or self.stack[-1] != tag:
            self.errors.append(f"</{tag}> при стеке {self.stack[-3:]}")
            return
        self.stack.pop()


def _parse_document(html: str) -> _BalanceParser:
    parser = _BalanceParser()
    parser.feed(html)
    parser.close()
    return parser


def _section_ids(html: str) -> list[str]:
    """Упорядоченные id секций страницы."""
    return re.findall(r'<section\b[^>]*\bid="([^"]+)"', html)


def _rendered(template_id: str) -> str:
    return render_template_draft(
        template_id, title="Курс Python", tutor_id="tutor-123"
    )


@pytest.mark.parametrize("template_id", ["course", "marathon"])
def test_template_renders_full_document(template_id):
    """Шаблон рендерит валидный полный документ без лишних мета-тегов."""
    html = _rendered(template_id)
    parser = _parse_document(html)

    assert html.lstrip().lower().startswith("<!doctype html>")
    assert parser.errors == []
    assert parser.stack == []
    assert html.count("<style>") == 1
    assert html.index("<style>") < html.index("</head>")
    assert "<title>Курс Python</title>" in html
    assert '<h1 class="hero__title" data-reveal>Курс Python</h1>' in html
    assert 'name="description"' not in html
    assert 'property="og:' not in html
    assert html.count('name="viewport"') == 1

    assert _section_ids(html) == EXPECTED_SECTIONS[template_id]
    assert html.index('class="hero"') < html.index('id="course-about"')
    assert html.index('id="signup"') < html.index("<footer")
    if template_id == "marathon":
        assert 'id="faq"' not in html
    else:
        assert 'id="faq"' in html

    assert 'href="/s/tutor-123"' in html
    for forbidden in (
        "{#",
        "#}",
        "ДЕМО",
        "COURSE_CSS__",
        "app.css",
        "fonts.googleapis.com",
        "fonts.gstatic.com",
        "http://",
        "https://",
        "//cdn",
    ):
        assert forbidden not in html, forbidden

    for font in (
        "/static/fonts/geist-cyrillic.woff2",
        "/static/fonts/geist-latin.woff2",
        "/static/fonts/geist-latin-ext.woff2",
    ):
        assert font in html
    assert ':root[data-theme="dark"]' in html
    assert "prefers-color-scheme: dark" in html
    assert html.count("landing-effects.js") == 1
    assert html.count("landing-auth.js") == 1
    assert html.index("landing-effects.js") < html.index("landing-auth.js")
    assert "data-theme-toggle" in html
    assert "theme-toggle__sun" in html
    assert "theme-toggle__moon" in html


@pytest.mark.parametrize("template_id", ["course", "marathon"])
def test_template_header_anchors_exist(template_id):
    """Каждый якорь шапки ведёт на фактическую секцию этой страницы."""
    html = _rendered(template_id)
    header = re.search(r'<header class="header".*?</header>', html, re.S)
    assert header is not None
    anchors = set(re.findall(r'href="(#[^"]+)"', header.group(0)))

    existing = {f"#{section_id}" for section_id in _section_ids(html)}
    assert anchors == EXPECTED_ANCHORS[template_id]
    assert anchors <= existing


@pytest.mark.parametrize("template_id", ["course", "marathon"])
def test_template_escapes_title_in_title_and_h1(template_id):
    """`<script>` из названия экранируется и в `<title>`, и в `<h1>`."""
    html = render_template_draft(
        template_id, title="<script>alert(1)</script>", tutor_id="t-1"
    )
    escaped = "&lt;script&gt;alert(1)&lt;/script&gt;"

    assert "<script>alert(1)</script>" not in html
    assert f"<title>{escaped}</title>" in html
    assert f">{escaped}</h1>" in html


def test_templates_are_distinct_by_structure():
    """Шаблоны различимы по составу и порядку секций, а не по текстам."""
    course = _rendered("course")
    marathon = _rendered("marathon")

    assert _section_ids(course) == EXPECTED_SECTIONS["course"]
    assert _section_ids(marathon) == EXPECTED_SECTIONS["marathon"]
    assert _section_ids(course) != _section_ids(marathon)
    assert 'id="faq"' in course
    assert 'id="faq"' not in marathon

    # Порядок различается: у курса тарифы выше преподавателя, у марафона —
    # ниже отзывов; список id не совпадает даже без текстов.
    assert course.index('id="course-pricing"') < course.index(
        'id="course-teacher"'
    )
    assert marathon.index('id="course-teacher"') < marathon.index(
        'id="course-reviews"'
    )
    assert marathon.index('id="course-reviews"') < marathon.index(
        'id="course-pricing"'
    )

    # Оба используют id и классы пяти курсовых блоков.
    for html in (course, marathon):
        for block_id in COURSE_BLOCK_IDS:
            assert f'id="{block_id}"' in html
        for class_name in (
            'class="education"',
            'class="steps"',
            'class="pricing"',
            'class="about__media"',
            'class="reviews"',
            'class="plan plan--popular"',
        ):
            assert class_name in html


@pytest.mark.parametrize("template_id", ["course", "marathon"])
def test_template_survives_editor_round_trip(template_id, client, owner, landing_root):
    """Черновик шаблона переживает загрузку в редактор и сохранение."""
    draft = _rendered(template_id)
    storage = LandingStorage(landing_root)
    storage.save_draft(draft)

    payload = _draft_payload(client.get("/tutor/landing/editor"))
    response = client.post(
        "/tutor/landing/draft",
        json={"html": payload["body"], "css": payload["css"]},
    )
    assert response.status_code == 200

    saved = storage.read_draft_html()
    assert saved.lstrip().lower().startswith("<!doctype html>")
    assert saved.count("<style>") == 1
    assert _section_ids(saved) == EXPECTED_SECTIONS[template_id]
    assert 'href="/s/tutor-123"' in saved
    assert '<h1 class="hero__title" data-reveal>Курс Python</h1>' in saved
    assert saved.count("landing-effects.js") == 1
    assert saved.count("landing-auth.js") == 1
    assert "background: var(" not in saved
    assert "background-color: var(--bg)" in saved


def _draft_payload(response):
    """Достаёт JSON черновика из `<script id="landing-draft">`."""
    import json

    match = re.search(
        r'<script type="application/json" id="landing-draft">(.*?)</script>',
        response.text,
        re.DOTALL,
    )
    assert match is not None, "JSON черновика не найден в странице редактора"
    return json.loads(match.group(1))


# --------------------------------------------------------------------------
# GET формы
# --------------------------------------------------------------------------


def test_form_requires_login(client, landing_root, single_mode):
    """Без сессии GET формы ведёт на вход."""
    response = client.get("/tutor/landing/new", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/tutor/login"


def test_form_is_not_found_in_multi_mode(
    client, tutor_factory, landing_root
):
    """Вне SINGLE_MODE форма отвечает 404."""
    tutor_factory(email=EMAIL, password=PASSWORD)
    client.post("/tutor/login", data={"email": EMAIL, "password": PASSWORD})

    assert client.get("/tutor/landing/new").status_code == 404


def test_form_fragment_has_fields_and_template_options(client, owner):
    """Форма отдаёт фрагмент с названием, слагом с префиксом и селектом."""
    response = client.get("/tutor/landing/new")

    assert response.status_code == 200
    html = response.text
    assert 'name="title"' in html
    assert 'name="slug"' in html
    assert "…/" in html
    assert 'name="template"' in html
    assert '<option value="course"' in html
    assert '<option value="marathon"' in html
    assert 'value="default"' not in html
    assert re_selected_course(html)
    # Полей контента в форме нет.
    assert 'name="content"' not in html
    assert "<textarea" not in html


def re_selected_course(html: str) -> bool:
    """У опции course в селекте стоит selected."""
    import re

    return re.search(
        r'<option value="course"\s+selected', html
    ) is not None


# --------------------------------------------------------------------------
# Валидация и ошибки
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("title", "error"),
    [
        ("", ERROR_TITLE_EMPTY),
        ("   ", ERROR_TITLE_EMPTY),
        ("x" * 101, ERROR_TITLE_LONG),
    ],
    ids=["empty", "spaces", "too-long"],
)
def test_title_validation(client, owner, landing_root, title, error):
    """Название проверяется только через validate_title, форма не закрывается."""
    response = _create(
        client, {"title": title, "slug": "python-course", "template": "course"}
    )

    assert response.status_code == 200
    assert error in response.text
    assert 'value="python-course"' in response.text
    assert not (landing_root / "python-course").exists()


@pytest.mark.parametrize(
    "slug",
    ["", "ab", "x" * 51, "Python", "курс", "-course", "course-", "a_b", "a/b"],
    ids=[
        "empty",
        "short",
        "long",
        "uppercase",
        "cyrillic",
        "leading-dash",
        "trailing-dash",
        "underscore",
        "slash",
    ],
)
def test_slug_format_validation(client, owner, landing_root, slug):
    """Невалидный формат слага — ошибка и отсутствие каталога."""
    response = _create(
        client, {"title": "Курс Python", "slug": slug, "template": "course"}
    )

    assert response.status_code == 200
    assert ERROR_SLUG_FORMAT in response.text
    assert 'value="Курс Python"' in response.text
    assert not landing_root.exists() or not any(landing_root.iterdir())


@pytest.mark.parametrize("slug", ["main", "assets", "lp"])
def test_reserved_slug_is_rejected(client, owner, landing_root, slug):
    """Зарезервированный слаг отклоняется с понятным сообщением."""
    response = _create(
        client, {"title": "Курс", "slug": slug, "template": "course"}
    )

    assert response.status_code == 200
    assert ERROR_SLUG_RESERVED in response.text
    assert not landing_root.exists() or not any(
        path.name == slug for path in landing_root.iterdir()
    )


def test_taken_slug_keeps_existing_meta(client, owner, landing_root):
    """Занятый слаг — ERROR_SLUG_TAKEN, мета первого не меняется."""
    create_landing(
        "python-course", "Первый курс", "course", draft_html="<p>1</p>"
    )
    storage = LandingStorage(landing_root, "python-course")
    before = storage.meta_path.read_text(encoding="utf-8")

    response = _create(
        client,
        {"title": "Второй курс", "slug": "python-course", "template": "course"},
    )

    assert response.status_code == 200
    assert ERROR_SLUG_TAKEN in response.text
    assert 'value="Второй курс"' in response.text
    assert storage.meta_path.read_text(encoding="utf-8") == before


def test_unknown_template_is_rejected_without_catalog(client, owner, landing_root):
    """Неизвестный id шаблона — ошибка, каталог не создаётся."""
    response = _create(
        client,
        {"title": "Курс", "slug": "python-course", "template": "unknown"},
    )

    assert response.status_code == 200
    assert ERROR_TEMPLATE_UNKNOWN in response.text
    assert not (landing_root / "python-course").exists()


def test_error_form_keeps_entered_values_and_template(
    client, owner, landing_root
):
    """При ошибке форма сохраняет название, слаг и выбранный шаблон."""
    response = _create(
        client,
        {"title": "Мой курс", "slug": "Bad Slug", "template": "marathon"},
    )

    assert response.status_code == 200
    html = response.text
    assert 'value="Мой курс"' in html
    assert 'value="Bad Slug"' in html
    assert ERROR_SLUG_FORMAT in html
    import re

    assert re.search(r'<option value="marathon"\s+selected', html)


def test_duplicate_title_is_allowed(client, owner, landing_root):
    """Уникальность названия не проверяется — важен только валидный слаг."""
    first = _create(
        client,
        {"title": "Курс Python", "slug": "first-course", "template": "course"},
    )
    second = _create(
        client,
        {"title": "Курс Python", "slug": "second-course", "template": "course"},
    )

    assert first.status_code == 303
    assert second.status_code == 303
    assert (landing_root / "first-course" / "draft.html").is_file()
    assert (landing_root / "second-course" / "draft.html").is_file()


# --------------------------------------------------------------------------
# Успешное создание
# --------------------------------------------------------------------------


def test_create_landing_plain_request_redirects_303(client, owner, landing_root):
    """Обычная форма получает 303 на список; создаются мета и черновик."""
    response = _create(
        client,
        {"title": "  Курс Python  ", "slug": "python-course", "template": "course"},
    )

    assert response.status_code == 303
    assert (
        response.headers["location"]
        == "/tutor/landing?status=created&slug=python-course"
    )

    storage = LandingStorage(landing_root, "python-course")
    meta = storage.read_meta()
    assert meta is not None
    assert meta.title == "Курс Python"
    assert meta.template == "course"
    assert storage.has_draft() is True
    assert storage.has_published() is False
    draft = storage.read_draft_html()
    assert "<!doctype html>" in draft.lower()
    assert "<style>" in draft
    assert "<title>Курс Python</title>" in draft
    assert f'href="/s/{owner}"' in draft


def test_create_landing_htmx_gets_hx_redirect(client, owner, landing_root):
    """htmx-запрос получает HX-Redirect, а не редирект с разметкой."""
    response = _create(
        client,
        {"title": "Курс", "slug": "python-course", "template": "marathon"},
        headers={"HX-Request": "true"},
    )

    assert response.status_code == 200
    assert (
        response.headers["hx-redirect"]
        == "/tutor/landing?status=created&slug=python-course"
    )
    assert (landing_root / "python-course" / "draft.html").is_file()


def test_render_error_leaves_no_files(client, owner, landing_root, monkeypatch):
    """Ошибка рендера до записи не оставляет каталога и меты."""
    view = importlib.import_module("app.landing.views.create_landing")

    def boom(*args, **kwargs):
        raise RuntimeError("шаблон сломан")

    monkeypatch.setattr(view, "render_template_draft", boom)

    response = _create(
        client,
        {"title": "Курс", "slug": "python-course", "template": "course"},
    )

    assert response.status_code == 200
    assert not (landing_root / "python-course").exists()


def test_create_landing_is_404_in_multi_mode(
    client, tutor_factory, landing_root
):
    """Вне SINGLE_MODE POST отвечает 404 и не создаёт файлов."""
    tutor_factory(email=EMAIL, password=PASSWORD)
    client.post("/tutor/login", data={"email": EMAIL, "password": PASSWORD})

    response = _create(
        client,
        {"title": "Курс", "slug": "python-course", "template": "course"},
    )

    assert response.status_code == 404
    assert not (landing_root / "python-course").exists()


def test_create_landing_requires_login(client, landing_root, single_mode):
    """Без сессии POST перенаправляет на вход и не создаёт файлов."""
    response = _create(
        client,
        {"title": "Курс", "slug": "python-course", "template": "course"},
    )

    assert response.status_code == 303
    assert response.headers["location"] == "/tutor/login"
    assert not (landing_root / "python-course").exists()


# --------------------------------------------------------------------------
# Плашка об успешном создании
# --------------------------------------------------------------------------


def test_created_banner_shown_for_known_course_slug(client, owner, landing_root):
    """Известный слаг из списка показывает плашку «Лендинг создан: /lp/<slug>»."""
    create_landing(
        "python-course", "Курс Python", "course", draft_html="<p>1</p>"
    )

    page = client.get(
        "/tutor/landing?status=created&slug=python-course"
    ).text

    assert "Лендинг создан: /lp/python-course" in page


@pytest.mark.parametrize(
    "query",
    [
        "status=created&slug=unknown-course",
        "status=created&slug=Bad_Slug",
        "status=created",
        "status=created&slug=main",
        "status=created&slug=",
    ],
    ids=["unknown", "invalid", "missing", "main", "empty"],
)
def test_created_banner_hidden_for_unknown_slug(client, owner, query):
    """Неизвестный, невалидный или отсутствующий слаг не показывает плашку."""
    page = client.get(f"/tutor/landing?{query}").text

    assert "Лендинг создан" not in page
