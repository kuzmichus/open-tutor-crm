"""HTTP-тесты действий с конкретным слагом лендинга (TOCRM-77).

Проверяются: параметр `?slug=` у редактора и действий, изоляция лендингов
друг от друга и от главной, удаление курсового лендинга, смена слага,
действия курсовых в списке, плашки статусов, границы доступа (сессия и
сингл-режим) и 404 на неизвестный/невалидный/зарезервированный слаг.

Сценарии идут тем же путём, что у пользователя: реальные маршруты, поля
форм и разметка страниц.
"""

import re

import pytest

from app.config import settings
from app.landing.services.landing_meta import LandingMeta
from app.landing.services.slug import (
    ERROR_SLUG_FORMAT,
    ERROR_SLUG_RESERVED,
)
from app.landing.services.storage import (
    ERROR_SLUG_TAKEN,
    ERROR_SLUG_UNCHANGED,
    LandingStorage,
    create_landing,
)

PASSWORD = "Секретный-Пароль-1"
EMAIL = "landing-actions@example.com"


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
    """Репетитор, вошедший в клиент."""
    tutor_id = tutor_factory(name="Анна Иванова", email=EMAIL, password=PASSWORD)
    _login(client)
    return tutor_id


def _course(slug="python-course", title="Курс Python", template="course"):
    """Создаёт курсовой лендинг с черновиком-маркером."""
    return create_landing(slug, title, template, draft_html=f"<p>{slug}</p>")


def _page_html(client, url="/tutor/landing", **params):
    response = client.get(url, params=params)
    assert response.status_code == 200
    return response.text


def _course_row(html, title):
    rows = re.findall(
        r'<article class="landing-row">(.*?)</article>', html, flags=re.S
    )
    for row in rows:
        if title in row:
            return row
    raise AssertionError(f"нет строки лендинга «{title}»")


def _main_row(html):
    return re.findall(
        r'<article class="landing-row">(.*?)</article>', html, flags=re.S
    )[0]


# --------------------------------------------------------------------------
# Редактор и сохранение черновика по слагу
# --------------------------------------------------------------------------


def test_course_draft_saved_only_for_selected_landing(
    client, owner, landing_root
):
    """Правка курсового меняет только его `draft.html`."""
    LandingStorage(landing_root).save_draft("<p>главная</p>")
    _course("python-course")
    _course("other-course")

    response = client.post(
        "/tutor/landing/draft",
        params={"slug": "python-course"},
        json={"html": "<p>Новая версия</p>", "css": ".x{color:red}"},
    )

    assert response.status_code == 200
    assert response.json()["message"] == "Сохранено"
    python = LandingStorage(landing_root, "python-course").read_draft_html()
    other = LandingStorage(landing_root, "other-course").read_draft_html()
    main = LandingStorage(landing_root).read_draft_html()
    assert "<p>Новая версия</p>" in python
    assert "other-course" in other
    assert main == "<p>главная</p>"


def test_course_draft_without_existing_uses_meta_title(
    client, owner, landing_root
):
    """Без черновика `<title>` курсового берётся из `meta.json`, а не профиля."""
    create_landing("python-course", "Курс Python", "course")

    client.post(
        "/tutor/landing/draft",
        params={"slug": "python-course"},
        json={"html": "<p>Новое</p>", "css": ""},
    )

    draft = LandingStorage(landing_root, "python-course").read_draft_html()
    assert "<title>Курс Python</title>" in draft
    assert "Анна Иванова" not in draft


def test_editor_course_creates_draft_from_own_template_and_navigation(
    client, owner, landing_root
):
    """Курсовой редактор создаёт черновик шаблоном меты и несёт слаг в ссылках."""
    create_landing("python-course", "Курс Python", "marathon")
    name = LandingStorage(landing_root).save_asset("photo.png", b"\x89PNG")

    response = client.get(
        "/tutor/landing/editor", params={"slug": "python-course"}
    )

    assert response.status_code == 200
    page = response.text
    assert response.headers["cache-control"] == "no-store"
    draft = LandingStorage(landing_root, "python-course").read_draft_html()
    assert draft is not None
    assert "<title>Курс Python</title>" in draft
    assert "Марафон" in draft
    # Панель и навигация: название лендинга и слаг в ссылках/сохранении.
    assert "Редактор: Курс Python" in page
    assert "Редактор лендинга" not in page
    assert "/tutor/landing/preview?slug=python-course" in page
    assert "/tutor/landing/draft?slug=python-course" in page
    # Ассеты общие для всех лендингов.
    assert f"/landing-assets/{name}" in page


def test_editor_course_unknown_template_without_draft_is_404(
    client, owner, landing_root
):
    """Неизвестный шаблон без черновика — 404 и ни одного файла."""
    create_landing("python-course", "Курс Python", "unknown")

    response = client.get(
        "/tutor/landing/editor", params={"slug": "python-course"}
    )

    assert response.status_code == 404
    assert not LandingStorage(landing_root, "python-course").has_draft()

    # С существующим черновиком редактор открывается как обычно.
    LandingStorage(landing_root, "python-course").save_draft("<p>ручной</p>")
    assert (
        client.get(
            "/tutor/landing/editor", params={"slug": "python-course"}
        ).status_code
        == 200
    )


# --------------------------------------------------------------------------
# Публикация, снятие и сброс
# --------------------------------------------------------------------------


def test_course_publish_and_unpublish_do_not_touch_main(
    client, owner, landing_root
):
    """Публикация курсового видна на `/lp/`, главная не меняется."""
    main = LandingStorage(landing_root)
    main.save_draft("<p>главная</p>")
    main.publish()
    main_index = main.index_path.read_text(encoding="utf-8")
    _course("python-course")

    response = client.post(
        "/tutor/landing/publish",
        params={"slug": "python-course"},
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert response.headers["location"] == (
        "/tutor/landing?status=published&slug=python-course"
    )
    public = client.get("/lp/python-course")
    assert public.status_code == 200
    assert "<p>python-course</p>" in public.text
    assert main.index_path.read_text(encoding="utf-8") == main_index

    response = client.post(
        "/tutor/landing/unpublish",
        params={"slug": "python-course"},
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert response.headers["location"] == (
        "/tutor/landing?status=unpublished&slug=python-course"
    )
    assert client.get("/lp/python-course").status_code == 404
    assert LandingStorage(landing_root, "python-course").has_draft()
    assert main.index_path.read_text(encoding="utf-8") == main_index


def test_course_publish_without_draft_is_no_draft(client, owner, landing_root):
    """Без черновика страница не создаётся, редирект с подсказкой."""
    create_landing("python-course", "Курс Python", "course")

    response = client.post(
        "/tutor/landing/publish",
        params={"slug": "python-course"},
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert response.headers["location"] == (
        "/tutor/landing?status=no-draft&slug=python-course"
    )
    storage = LandingStorage(landing_root, "python-course")
    assert not storage.has_published()


def test_reset_course_uses_own_template_and_keeps_publication(
    client, owner, landing_root
):
    """Сброс курсового перезаписывает черновик его шаблоном и названием."""
    create_landing(
        "python-course", "Курс Python", "marathon", draft_html="<p>старое</p>"
    )
    storage = LandingStorage(landing_root, "python-course")
    storage.publish()
    published = storage.index_path.read_text(encoding="utf-8")

    response = client.post(
        "/tutor/landing/reset",
        params={"slug": "python-course"},
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert response.headers["location"] == (
        "/tutor/landing?status=reset&slug=python-course"
    )
    draft = storage.read_draft_html()
    assert "<title>Курс Python</title>" in draft
    assert "Марафон" in draft
    assert "старое" not in draft
    # Публикация не тронута.
    assert storage.index_path.read_text(encoding="utf-8") == published


def test_reset_course_with_unavailable_template_keeps_draft(
    client, owner, landing_root
):
    """Неизвестный шаблон при сбросе — плашка-ошибка, черновик не изменён."""
    create_landing(
        "python-course", "Курс Python", "unknown", draft_html="<p>старое</p>"
    )
    storage = LandingStorage(landing_root, "python-course")

    response = client.post(
        "/tutor/landing/reset",
        params={"slug": "python-course"},
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert response.headers["location"] == (
        "/tutor/landing?status=reset-unavailable&slug=python-course"
    )
    assert storage.read_draft_html() == "<p>старое</p>"

    page = _page_html(
        client, status="reset-unavailable", slug="python-course"
    )
    assert "Шаблон лендинга недоступен — черновик не изменён." in page
    assert 'role="alert"' in page


def test_reset_main_keeps_previous_behaviour(client, owner, landing_root):
    """Сброс главного — шаблон профиля и прежний адрес без слага."""
    response = client.post("/tutor/landing/reset", follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == "/tutor/landing?status=reset"
    draft = LandingStorage(landing_root).read_draft_html()
    assert "Анна Иванова" in draft


# --------------------------------------------------------------------------
# Удаление курсового лендинга
# --------------------------------------------------------------------------


def test_delete_course_removes_catalog_and_frees_slug(
    client, owner, landing_root
):
    """Удаление убирает каталог, ассеты и главная остаются."""
    main = LandingStorage(landing_root)
    main.save_draft("<p>главная</p>")
    main.publish()
    name = main.save_asset("photo.png", b"\x89PNG")
    _course("python-course")
    LandingStorage(landing_root, "python-course").publish()

    response = client.post(
        "/tutor/landing/delete",
        params={"slug": "python-course"},
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert response.headers["location"] == (
        "/tutor/landing?status=deleted&slug=python-course"
    )
    assert not (landing_root / "python-course").exists()
    assert client.get("/lp/python-course").status_code == 404
    assert (
        client.get(
            "/tutor/landing/editor", params={"slug": "python-course"}
        ).status_code
        == 404
    )
    assert (landing_root / "assets" / name).is_file()
    assert main.has_published()

    # Слаг снова свободен для создания.
    create_landing("python-course", "Новый курс", "course")
    assert (landing_root / "python-course").is_dir()


def test_delete_uses_hx_redirect_for_htmx(client, owner, landing_root):
    """htmx получает `HX-Redirect` на список с плашкой `deleted`."""
    _course("python-course")

    response = client.post(
        "/tutor/landing/delete",
        params={"slug": "python-course"},
        headers={"HX-Request": "true"},
        follow_redirects=False,
    )

    assert response.status_code == 200
    assert response.headers["hx-redirect"] == (
        "/tutor/landing?status=deleted&slug=python-course"
    )
    assert "location" not in response.headers
    assert not (landing_root / "python-course").exists()


def test_delete_main_and_unknown_are_404(client, owner, landing_root):
    """Главный, неизвестный и каталог без меты удалить нельзя."""
    LandingStorage(landing_root).save_draft("<p>главная</p>")
    landing_root.joinpath("manual-course").mkdir()

    for slug in (None, "main", "unknown-course", "manual-course"):
        params = {} if slug is None else {"slug": slug}
        assert (
            client.post(
                "/tutor/landing/delete", params=params, follow_redirects=False
            ).status_code
            == 404
        )

    assert (landing_root / "main" / "draft.html").is_file()
    assert (landing_root / "manual-course").is_dir()


# --------------------------------------------------------------------------
# Смена слага курсового лендинга
# --------------------------------------------------------------------------


def test_rename_course_moves_publication_and_keeps_files(
    client, owner, landing_root
):
    """Новый слаг отдаёт публикацию, старый — 404; черновик и бэкап целы."""
    _course("python-course")
    storage = LandingStorage(landing_root, "python-course")
    storage.publish()
    storage.save_draft("<p>вторая</p>")
    storage.publish()
    draft = storage.draft_path.read_text(encoding="utf-8")
    prev = storage.prev_path.read_text(encoding="utf-8")

    response = client.post(
        "/tutor/landing/rename",
        params={"slug": "python-course"},
        data={"new_slug": "python-pro"},
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert response.headers["location"] == (
        "/tutor/landing?status=renamed&slug=python-pro"
    )
    new = LandingStorage(landing_root, "python-pro")
    assert new.draft_path.read_text(encoding="utf-8") == draft
    assert new.prev_path.read_text(encoding="utf-8") == prev
    assert new.read_meta() == LandingMeta(
        "python-pro", "Курс Python", "course", new.read_meta().created_at
    )
    assert client.get("/lp/python-pro").status_code == 200
    old = client.get("/lp/python-course", follow_redirects=False)
    assert old.status_code == 404
    assert "location" not in old.headers


def test_rename_success_uses_hx_redirect_for_htmx(client, owner, landing_root):
    """htmx получает `HX-Redirect`, а не 303."""
    _course("python-course")

    response = client.post(
        "/tutor/landing/rename",
        params={"slug": "python-course"},
        data={"new_slug": "python-pro"},
        headers={"HX-Request": "true"},
        follow_redirects=False,
    )

    assert response.status_code == 200
    assert response.headers["hx-redirect"] == (
        "/tutor/landing?status=renamed&slug=python-pro"
    )


def test_rename_form_prefills_current_slug(client, owner, landing_root):
    """GET-форма показывает только слаг, предзаполненный текущим."""
    _course("python-course", "Курс Python")

    response = client.get(
        "/tutor/landing/rename", params={"slug": "python-course"}
    )

    assert response.status_code == 200
    page = response.text
    assert 'name="new_slug"' in page
    assert 'value="python-course"' in page
    assert "Курс Python" in page
    assert 'name="title"' not in page


@pytest.mark.parametrize(
    ("new_slug", "message"),
    [
        ("python-course", ERROR_SLUG_UNCHANGED),
        ("other-course", ERROR_SLUG_TAKEN),
        ("assets", ERROR_SLUG_RESERVED),
        ("ab", ERROR_SLUG_FORMAT),
    ],
    ids=["same", "taken", "reserved", "invalid"],
)
def test_rename_errors_keep_form_and_disk(
    client, owner, landing_root, new_slug, message
):
    """Ошибка смены слага — 200 с формой, текстом и введённым значением."""
    _course("python-course")
    create_landing("other-course", "Другой курс", "course")
    before = (landing_root / "python-course" / "meta.json").read_text(
        encoding="utf-8"
    )

    response = client.post(
        "/tutor/landing/rename",
        params={"slug": "python-course"},
        data={"new_slug": new_slug},
        follow_redirects=False,
    )

    assert response.status_code == 200
    assert message in response.text
    assert f'value="{new_slug}"' in response.text
    assert (landing_root / "python-course" / "meta.json").read_text(
        encoding="utf-8"
    ) == before
    assert (landing_root / "other-course").is_dir()


def test_rename_race_returns_taken_error(client, owner, landing_root, monkeypatch):
    """Гонка на перемещении — ошибка занятого слага, чужой каталог цел."""
    _course("python-course")
    race = landing_root / "python-pro"
    race.mkdir()
    (race / "meta.json").write_text("чужое", encoding="utf-8")

    def fail_rename(*args, **kwargs):
        raise FileExistsError(str(race))

    monkeypatch.setattr("app.landing.services.storage.os.rename", fail_rename)

    response = client.post(
        "/tutor/landing/rename",
        params={"slug": "python-course"},
        data={"new_slug": "python-pro"},
        follow_redirects=False,
    )

    assert response.status_code == 200
    assert ERROR_SLUG_TAKEN in response.text
    assert (race / "meta.json").read_text(encoding="utf-8") == "чужое"
    assert (landing_root / "python-course").is_dir()


# --------------------------------------------------------------------------
# Неизвестный слаг, slug=main и границы доступа
# --------------------------------------------------------------------------


@pytest.mark.parametrize("slug", ["unknown", "../secret", "Python", "assets"])
def test_unknown_and_invalid_slug_is_404_everywhere(
    client, owner, landing_root, slug
):
    """Неизвестный/невалидный/зарезервированный слаг — 404 во всех маршрутах."""
    params = {"slug": slug}
    assert client.get("/tutor/landing/editor", params=params).status_code == 404
    assert client.get("/tutor/landing/preview", params=params).status_code == 404
    assert (
        client.post(
            "/tutor/landing/draft",
            params=params,
            json={"html": "<p>x</p>", "css": ""},
        ).status_code
        == 404
    )
    for action in ("publish", "unpublish", "reset", "delete"):
        assert (
            client.post(
                f"/tutor/landing/{action}", params=params, follow_redirects=False
            ).status_code
            == 404
        ), action
    assert client.get("/tutor/landing/rename", params=params).status_code == 404
    assert (
        client.post(
            "/tutor/landing/rename",
            params=params,
            data={"new_slug": "new-course"},
            follow_redirects=False,
        ).status_code
        == 404
    )


def test_course_without_meta_is_404_everywhere(client, owner, landing_root):
    """Каталог с валидным слагом без меты не существует ни для одного действия."""
    landing_root.joinpath("manual-course").mkdir(parents=True)
    params = {"slug": "manual-course"}

    assert client.get("/tutor/landing/editor", params=params).status_code == 404
    assert client.get("/tutor/landing/preview", params=params).status_code == 404
    assert (
        client.post(
            "/tutor/landing/publish", params=params, follow_redirects=False
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/tutor/landing/delete", params=params, follow_redirects=False
        ).status_code
        == 404
    )
    assert (
        client.get("/tutor/landing/rename", params=params).status_code == 404
    )
    # Диск не тронут.
    assert (landing_root / "manual-course").is_dir()


def test_slug_main_works_as_main_for_six_routes(client, owner, landing_root):
    """`slug=main` равнозначен отсутствию параметра у шести маршрутов."""
    assert (
        client.get("/tutor/landing/editor", params={"slug": "main"}).status_code
        == 200
    )
    assert (landing_root / "main" / "draft.html").is_file()

    assert (
        client.get("/tutor/landing/preview", params={"slug": "main"}).status_code
        == 200
    )
    saved = client.post(
        "/tutor/landing/draft",
        params={"slug": "main"},
        json={"html": "<p>main</p>", "css": ""},
    )
    assert saved.status_code == 200

    published = client.post(
        "/tutor/landing/publish",
        params={"slug": "main"},
        follow_redirects=False,
    )
    assert published.headers["location"] == "/tutor/landing?status=published"

    unpublished = client.post(
        "/tutor/landing/unpublish",
        params={"slug": "main"},
        follow_redirects=False,
    )
    assert unpublished.headers["location"] == "/tutor/landing?status=unpublished"

    reset = client.post(
        "/tutor/landing/reset",
        params={"slug": "main"},
        follow_redirects=False,
    )
    assert reset.headers["location"] == "/tutor/landing?status=reset"


def test_main_cannot_be_deleted_or_renamed(client, owner, landing_root):
    """Удаление и смена слага главного — 404 и для GET-формы."""
    for params in ({}, {"slug": "main"}):
        assert (
            client.post(
                "/tutor/landing/delete", params=params, follow_redirects=False
            ).status_code
            == 404
        )
        assert (
            client.get("/tutor/landing/rename", params=params).status_code
            == 404
        )
        assert (
            client.post(
                "/tutor/landing/rename",
                params=params,
                data={"new_slug": "new-main"},
                follow_redirects=False,
            ).status_code
            == 404
        )


def test_new_routes_require_login(client, landing_root, single_mode):
    """Без сессии все маршруты ведут на вход и ничего не пишут."""
    for url in (
        "/tutor/landing/editor",
        "/tutor/landing/preview",
        "/tutor/landing/rename",
    ):
        response = client.get(url, follow_redirects=False)
        assert response.status_code == 303
        assert response.headers["location"] == "/tutor/login"

    for url in (
        "/tutor/landing/draft",
        "/tutor/landing/publish",
        "/tutor/landing/unpublish",
        "/tutor/landing/reset",
        "/tutor/landing/delete",
        "/tutor/landing/rename",
    ):
        response = client.post(
            url,
            params={"slug": "python-course"},
            data={"new_slug": "new-course"},
            follow_redirects=False,
        )
        assert response.status_code == 303, url
        assert response.headers["location"] == "/tutor/login"

    assert not landing_root.exists()


def test_new_routes_are_404_in_multi_mode(
    client, tutor_factory, landing_root
):
    """Вне SINGLE_MODE новые и параметризованные маршруты отвечают 404."""
    tutor_factory(email=EMAIL, password=PASSWORD)
    _login(client)

    assert (
        client.get(
            "/tutor/landing/editor", params={"slug": "python-course"}
        ).status_code
        == 404
    )
    assert (
        client.get(
            "/tutor/landing/preview", params={"slug": "python-course"}
        ).status_code
        == 404
    )
    assert (
        client.get(
            "/tutor/landing/rename", params={"slug": "python-course"}
        ).status_code
        == 404
    )
    for action in (
        "draft",
        "publish",
        "unpublish",
        "reset",
        "delete",
        "rename",
    ):
        assert (
            client.post(
                f"/tutor/landing/{action}",
                params={"slug": "python-course"},
                data={"new_slug": "new-course"},
                follow_redirects=False,
            ).status_code
            == 404
        ), action


# --------------------------------------------------------------------------
# Список и плашки
# --------------------------------------------------------------------------


def test_course_row_has_full_actions_with_slug(client, owner, landing_root):
    """Действия курсового несут `?slug=`, главный новых кнопок не имеет."""
    _course("python-course")
    storage = LandingStorage(landing_root, "python-course")
    storage.publish()
    storage.save_draft("<p>черновик</p>")

    page = _page_html(client)
    row = _course_row(page, "Курс Python")
    main = _main_row(page)

    for fragment in (
        "/tutor/landing/preview?slug=python-course",
        "/tutor/landing/publish?slug=python-course",
        "/tutor/landing/unpublish?slug=python-course",
        "/tutor/landing/editor?slug=python-course",
        "/tutor/landing/reset?slug=python-course",
        "/tutor/landing/rename?slug=python-course",
        "/tutor/landing/delete?slug=python-course",
    ):
        assert fragment in row, fragment
    assert "Сменить слаг" in row
    assert "Удалить" in row
    assert "Точно удалить?" in row

    assert "?slug=" not in main
    assert "Сменить слаг" not in main
    assert "Удалить" not in main


def test_course_without_draft_can_be_created_from_own_template(
    client, owner, landing_root
):
    """«Создать черновик» курсового вызывает reset со слагом."""
    create_landing("python-course", "Курс Python", "course")

    page = _page_html(client)
    row = _course_row(page, "Курс Python")
    assert "Создать черновик" in row
    assert "/tutor/landing/reset?slug=python-course" in row


def test_course_status_banners_include_address(client, owner, landing_root):
    """Плашки курсового содержат `/lp/<slug>` и показываются по правилам."""
    _course("python-course")

    published = _page_html(
        client, status="published", slug="python-course"
    )
    assert "Страница опубликована — она открывается на /lp/python-course." in published

    unpublished = _page_html(
        client, status="unpublished", slug="python-course"
    )
    assert "Страница снята с публикации (/lp/python-course)." in unpublished

    deleted = _page_html(client, status="deleted", slug="python-course")
    assert "Лендинг /lp/python-course удалён." in deleted

    renamed = _page_html(client, status="renamed", slug="python-course")
    assert "Слаг изменён — страница доступна по /lp/python-course." in renamed

    reset = _page_html(client, status="reset", slug="python-course")
    assert "Черновик создан заново из шаблона лендинга." in reset


def test_deleted_banner_shows_for_absent_valid_slug(
    client, owner, landing_root
):
    """`deleted` показывается, даже если лендинга уже нет."""
    page = _page_html(client, status="deleted", slug="gone-course")
    assert "Лендинг /lp/gone-course удалён." in page


def test_banners_are_not_shown_for_unknown_or_invalid_slug(
    client, owner, landing_root
):
    """Неизвестный, невалидный или зарезервированный слаг плашку не показывает."""
    _course("python-course")

    # `deleted` сюда не входит: лендинга после удаления уже нет, поэтому
    # плашка держится на валидном формате слага (см. отдельный тест).
    for status in ("published", "renamed", "reset"):
        page = _page_html(client, status=status, slug="unknown-course")
        assert "открывается на /lp/" not in page
        assert "Слаг изменён" not in page
        assert "создан заново" not in page

    page = _page_html(client, status="deleted", slug="../secret")
    assert "удалён" not in page
    page = _page_html(client, status="deleted", slug="assets")
    assert "удалён" not in page


def test_invalid_slug_does_not_show_main_banner(client, owner, landing_root):
    """Явный невалидный, пустой или зарезервированный слаг — не главный."""
    _course("python-course")
    main_texts = (
        "Страница опубликована — она открывается на главной.",
        "Страница снята с публикации.",
        "Черновик создан заново из профиля.",
        "Черновика пока нет — сначала создайте его из профиля.",
    )

    for status in ("published", "unpublished", "reset", "no-draft"):
        for slug in ("", "main", "../secret", "assets", "lp", "Python"):
            page = _page_html(client, status=status, slug=slug)
            for text in main_texts:
                assert text not in page, (status, slug, text)


def test_main_banners_keep_previous_texts(client, owner, landing_root):
    """У главного прежние тексты без слага."""
    published = _page_html(client, status="published")
    assert "Страница опубликована — она открывается на главной." in published
    unpublished = _page_html(client, status="unpublished")
    assert "Страница снята с публикации." in unpublished
    reset = _page_html(client, status="reset")
    assert "Черновик создан заново из профиля." in reset
    no_draft = _page_html(client, status="no-draft")
    assert "Черновика пока нет — сначала создайте его из профиля." in no_draft