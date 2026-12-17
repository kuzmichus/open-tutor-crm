"""Тесты страницы-списка лендингов (`GET /tutor/landing`).

Проверяются: доступ (сессия и сингл-режим), заголовок «Лендинги»,
главный лендинг первым с бейджем «главная» и прежними действиями,
пустое состояние, статусы и строки курсовых лендингов, дата создания
и единственная кнопка «Создать лендинг» в шапке.
"""

import re
from datetime import UTC, datetime

import pytest

from app.config import settings
from app.landing.services.landing_meta import LandingMeta
from app.landing.services.storage import (
    LandingStorage,
    create_landing,
)

PASSWORD = "Секретный-Пароль-1"
EMAIL = "landing-list@example.com"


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
    """Репетитор, вошедший в клиент."""
    tutor_factory(name="Анна Иванова", email=EMAIL, password=PASSWORD)
    client.post(
        "/tutor/login",
        data={"email": EMAIL, "password": PASSWORD},
        follow_redirects=False,
    )


def _page_html(client, url="/tutor/landing"):
    response = client.get(url)
    assert response.status_code == 200
    return response.text


def _course_rows(html: str) -> list[str]:
    """Фрагменты строк курсовых лендингов в порядке вывода."""
    rows = re.findall(
        r'<article class="landing-row">(.*?)</article>', html, flags=re.S
    )
    # Первая строка — всегда главный лендинг.
    return rows[1:]


def _row_for(html: str, title: str) -> str:
    for row in _course_rows(html):
        if title in row:
            return row
    raise AssertionError(f"нет строки курсового лендинга «{title}»")


# --------------------------------------------------------------------------
# Доступ
# --------------------------------------------------------------------------


def test_list_requires_login(client, landing_root, single_mode):
    """Без сессии страница-список ведёт на вход."""
    response = client.get("/tutor/landing", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/tutor/login"


def test_list_is_not_found_in_multi_mode(
    client, tutor_factory, landing_root
):
    """Вне SINGLE_MODE страница-список отвечает 404."""
    tutor_factory(email=EMAIL, password=PASSWORD)
    client.post("/tutor/login", data={"email": EMAIL, "password": PASSWORD})

    assert client.get("/tutor/landing").status_code == 404


# --------------------------------------------------------------------------
# Пустое состояние и главный лендинг
# --------------------------------------------------------------------------


def test_empty_state_shows_main_and_empty_courses_text(client, owner):
    """Главный показывается как обычно, под ним текст пустого состояния."""
    page = _page_html(client)

    assert "<h1>Лендинги</h1>" in page
    assert "главная" in page
    assert "Пусто" in page
    assert "Курсовых лендингов пока нет" in page
    assert page.count("Создать лендинг") == 1
    assert "Создать черновик" in page
    assert "Страница ещё не создана" in page
    assert "Предпросмотр" not in page
    assert "Опубликовать" not in page
    # У главного ещё нет записи — дата пустая, выводится прочерк.
    assert "—" in page


def test_main_landing_has_all_actions_and_badge(client, owner, landing_root):
    """Первая строка — главный с бейджем «главная» и полным набором действий."""
    storage = LandingStorage(landing_root)
    storage.save_draft("<html><body>Главная</body></html>")
    client.post("/tutor/landing/publish")

    page = _page_html(client)
    rows = re.findall(
        r'<article class="landing-row">(.*?)</article>', page, flags=re.S
    )
    main_row = rows[0]

    assert "главная" in main_row
    assert "Опубликован" in main_row
    assert "Предпросмотр" in main_row
    assert "Опубликовать" in main_row
    assert "Снять с публикации" in main_row
    assert "Редактировать" in main_row
    assert "Вернуть шаблон" in main_row
    assert "открывается на главной" in main_row
    assert "Создать лендинг" in page
    assert page.count("Создать лендинг") == 1


def test_draft_state_hides_editor_link(client, owner):
    """В состоянии черновика ссылки на редактор на странице нет."""
    client.post("/tutor/landing/reset")

    page = _page_html(client)
    main_row = re.findall(
        r'<article class="landing-row">(.*?)</article>', page, flags=re.S
    )[0]

    assert "Черновик" in main_row
    assert 'href="/tutor/landing/editor"' not in page
    assert "Редактировать" not in page


def test_main_landing_date_appears_after_first_record(client, owner):
    """После первой записи у главного появляется дата в формате ДД.ММ.ГГГГ."""
    _page_html(client)
    client.post("/tutor/landing/reset")

    page = _page_html(client)
    main_row = re.findall(
        r'<article class="landing-row">(.*?)</article>', page, flags=re.S
    )[0]
    assert "—" not in main_row
    assert re.search(r"\b\d{2}\.\d{2}\.\d{4}\b", main_row)


def test_first_open_migrates_legacy_layout_before_reading_list(
    client, owner, landing_root
):
    """Первое открытие списка на старой раскладке уже показывает дату."""
    landing_root.mkdir()
    (landing_root / "draft.html").write_text(
        "<html><body>Старый черновик</body></html>", encoding="utf-8"
    )

    page = _page_html(client)
    main_row = re.findall(
        r'<article class="landing-row">(.*?)</article>', page, flags=re.S
    )[0]

    assert (landing_root / "main" / "draft.html").is_file()
    assert (landing_root / "main" / "meta.json").is_file()
    assert "—" not in main_row
    assert re.search(r"\b\d{2}\.\d{2}\.\d{4}\b", main_row)


# --------------------------------------------------------------------------
# Курсовые лендинги
# --------------------------------------------------------------------------


def test_course_statuses_and_rows(client, owner, landing_root):
    """Статусы по файлам, ссылка только у опубликованного, шаблон скрыт."""
    create_landing(
        "published-course", "Опубликованный курс", "course", draft_html="<p>1</p>"
    )
    published = LandingStorage(landing_root, "published-course")
    published.publish()

    create_landing(
        "draft-course", "Черновой курс", "marathon", draft_html="<p>2</p>"
    )

    create_landing("empty-course", "Пустой курс", "course")

    page = _page_html(client)
    published_row = _row_for(page, "Опубликованный курс")
    draft_row = _row_for(page, "Черновой курс")
    empty_row = _row_for(page, "Пустой курс")

    assert "Опубликован" in published_row
    assert 'href="/lp/published-course"' in published_row
    assert 'target="_blank"' in published_row

    assert "Черновик" in draft_row
    assert "/lp/draft-course" in draft_row
    assert 'href="/lp/draft-course"' not in draft_row

    assert "Пусто" in empty_row
    assert "/lp/empty-course" in empty_row
    assert 'href="/lp/empty-course"' not in empty_row

    for row in (published_row, draft_row, empty_row):
        assert re.search(r"\b\d{2}\.\d{2}\.\d{4}\b", row)
        # Шаблон лендинга в строке не показывается.
        assert "Онлайн-курс" not in row
        assert "Марафон" not in row


def test_published_wins_over_draft_in_course_status(client, owner, landing_root):
    """При наличии публикации показывается «Опубликован», даже если есть черновик."""
    create_landing(
        "both-course", "Курс с публикацией", "course", draft_html="<p>1</p>"
    )
    LandingStorage(landing_root, "both-course").publish()

    row = _row_for(_page_html(client), "Курс с публикацией")
    assert "Опубликован" in row
    assert "Черновик" not in row


def test_courses_are_ordered_newest_first(client, owner, landing_root):
    """Курсовые идут от новых к старым в порядке list_landings."""
    create_landing("older-course", "Старый курс", "course")
    create_landing("newer-course", "Новый курс", "course")
    LandingStorage(landing_root, "older-course").write_meta(
        LandingMeta(
            "older-course", "Старый курс", "course", datetime(2026, 1, 1, tzinfo=UTC)
        )
    )
    LandingStorage(landing_root, "newer-course").write_meta(
        LandingMeta(
            "newer-course", "Новый курс", "course", datetime(2026, 1, 2, tzinfo=UTC)
        )
    )

    page = _page_html(client)
    assert page.index("Новый курс") < page.index("Старый курс")
    assert "Курсовых лендингов пока нет" not in page
