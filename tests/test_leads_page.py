"""Тесты страницы заявок: вкладки, список, счётчик и таблица форм."""

import html
from datetime import UTC, datetime

from app.database import SessionLocal
from app.lead.models.lead import Lead

PASSWORD = "Секретный-Пароль-1"


def _login(client, tutor_factory, email="leads-page@example.com"):
    """Репетитор и вход под ним; возвращает id репетитора."""
    tutor_id = tutor_factory(name="Заявляющий", email=email, password=PASSWORD)
    client.post(
        "/tutor/login",
        data={"email": email, "password": PASSWORD},
        follow_redirects=False,
    )
    return tutor_id


def _lead_html_cells(response_text: str, needle: str) -> str:
    """Фрагмент строки таблицы, содержащей `needle`."""
    start = response_text.index(needle)
    row_start = response_text.rindex("<tr", 0, start)
    row_end = response_text.index("</tr>", start) + len("</tr>")
    return response_text[row_start:row_end]


def test_leads_page_requires_session(client):
    """Без сессии страница заявок перенаправляет на вход."""
    response = client.get("/tutor/leads", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/tutor/login"


def test_default_tab_is_leads(client, tutor_factory):
    """Без параметра вкладки открыта «Заявки»."""
    _login(client, tutor_factory)
    response = client.get("/tutor/leads")
    assert response.status_code == 200
    assert "Заявки" in response.text
    assert 'aria-current="page"' in response.text
    assert "Новые" in response.text
    assert "Формы" in response.text


def test_forms_tab_is_kept_by_url(client, tutor_factory):
    """`?tab=forms` открывает вкладку форм, неизвестное значение — «Заявки»."""
    _login(client, tutor_factory, email="leads-tab@example.com")
    forms_page = client.get("/tutor/leads?tab=forms")
    assert forms_page.status_code == 200
    assert "Форм пока нет" in forms_page.text
    assert 'href="/tutor/leads?tab=forms"' in forms_page.text

    unknown = client.get("/tutor/leads?tab=unknown")
    assert unknown.status_code == 200
    assert "Новые" in unknown.text
    assert "Форм пока нет" not in unknown.text


def test_list_shows_only_new_by_default_and_sorted_newest_first(
    client, tutor_factory, lead_form_factory, lead_factory
):
    """Список фильтрует по статусу и сортирует новые заявки сверху."""
    tutor_id = _login(client, tutor_factory, email="leads-list@example.com")
    form_id = lead_form_factory(tutor_id=tutor_id, name="Форма для проверки")
    older_id = lead_factory(
        form_id=form_id,
        status="new",
        created_at=datetime(2026, 10, 1, 9, 0, tzinfo=UTC),
        fields=[{"key": "student_name", "label": "Имя", "value": "Первая"}],
    )
    newer_id = lead_factory(
        form_id=form_id,
        status="new",
        created_at=datetime(2026, 10, 2, 9, 0, tzinfo=UTC),
        fields=[{"key": "student_name", "label": "Имя", "value": "Вторая"}],
    )
    processed_id = lead_factory(
        form_id=form_id,
        status="processed",
        created_at=datetime(2026, 10, 3, 9, 0, tzinfo=UTC),
        fields=[{"key": "student_name", "label": "Имя", "value": "Обработанная"}],
    )

    page = client.get("/tutor/leads").text
    assert "Вторая" in page and "Первая" in page
    assert "Обработанная" not in page
    assert page.index("Вторая") < page.index("Первая")

    processed = client.get("/tutor/leads?status=processed").text
    assert "Обработанная" in processed
    assert "Вторая" not in processed
    assert "Первая" not in processed


def test_list_partial_filters_and_returns_fragment(
    client, tutor_factory, lead_form_factory, lead_factory
):
    """Партиал `/tutor/leads/list` отдаёт таблицу выбранного статуса."""
    tutor_id = _login(client, tutor_factory, email="leads-partial@example.com")
    form_id = lead_form_factory(tutor_id=tutor_id)
    lead_factory(
        form_id=form_id,
        fields=[{"key": "student_name", "label": "Имя", "value": "Новая заявка"}],
    )
    lead_factory(
        form_id=form_id,
        status="processed",
        fields=[{"key": "student_name", "label": "Имя", "value": "Старая заявка"}],
    )
    response = client.get("/tutor/leads/list?status=processed")
    assert response.status_code == 200
    assert "Старая заявка" in response.text
    assert "Новая заявка" not in response.text
    assert "<html" not in response.text.lower()


def test_list_columns_fallback_and_dashes(
    client, tutor_factory, lead_form_factory, lead_factory
):
    """Имя/телефон берутся из родителя, если ученика нет; пустое — прочерк."""
    tutor_id = _login(client, tutor_factory, email="leads-fallback@example.com")
    form_id = lead_form_factory(tutor_id=tutor_id, name="Форма с родителем")
    lead_factory(
        form_id=form_id,
        comment=None,
        fields=[
            {"key": "parent_name", "label": "Имя родителя", "value": "Ольга"},
            {"key": "parent_phone", "label": "Телефон родителя", "value": "+7 111"},
        ],
    )
    lead_factory(
        form_id=form_id,
        fields=[{"key": "student_name", "label": "Имя", "value": "Без телефона"}],
    )

    page = client.get("/tutor/leads").text
    parent_row = _lead_html_cells(page, "Ольга")
    assert "+7 111" in parent_row
    assert "Форма с родителем" in parent_row
    assert "—" in parent_row

    empty_row = _lead_html_cells(page, "Без телефона")
    # Телефон и примечание пустые — оба колонки с прочерком.
    assert empty_row.count("—") >= 2


def test_count_partial_returns_number_or_empty_body(
    client, tutor_factory, lead_form_factory, lead_factory
):
    """Счётчик сайдбара считает только свои новые заявки; ноль — пусто."""
    tutor_id = _login(client, tutor_factory, email="leads-count@example.com")
    form_id = lead_form_factory(tutor_id=tutor_id)
    lead_factory(form_id=form_id, status="new")
    lead_factory(form_id=form_id, status="new")
    lead_factory(form_id=form_id, status="processed")

    count = client.get("/tutor/leads/count")
    assert count.status_code == 200
    assert count.text == "2"

    with SessionLocal() as session:
        session.query(Lead).filter(Lead.form_id == form_id).update(
            {"status": "processed"}
        )
        session.commit()

    empty = client.get("/tutor/leads/count")
    assert empty.status_code == 200
    assert empty.text == ""


def test_forms_partial_counts_and_actions(
    client, tutor_factory, lead_form_factory, lead_factory
):
    """Таблица форм: порядок создания, счётчики и действия со ссылкой/iframe."""
    tutor_id = _login(client, tutor_factory, email="leads-forms@example.com")
    first_id = lead_form_factory(
        tutor_id=tutor_id,
        name="Первая форма",
        created_at=datetime(2026, 10, 1, 9, 0, tzinfo=UTC),
    )
    second_id = lead_form_factory(
        tutor_id=tutor_id,
        name="Вторая форма",
        created_at=datetime(2026, 10, 2, 9, 0, tzinfo=UTC),
    )
    lead_factory(form_id=first_id, status="new")
    lead_factory(form_id=first_id, status="processed")

    response = client.get("/tutor/leads/forms")
    assert response.status_code == 200
    text = response.text
    assert text.index("Первая форма") < text.index("Вторая форма")

    raw = html.unescape(text)
    assert f"http://testserver/f/{first_id}" in raw
    assert (
        f'<iframe src="http://testserver/f/{first_id}" '
        'width="100%" height="700" frameborder="0"></iframe>'
    ) in raw
    first_row = _lead_html_cells(text, "Первая форма")
    assert '<td class="lead-table__cell">2</td>' in first_row
    assert '<td class="lead-table__cell">1</td>' in first_row
    assert "Редактировать" in first_row

    second_row = _lead_html_cells(text, "Вторая форма")
    assert '<td class="lead-table__cell">0</td>' in second_row
    assert f"/f/{second_id}" not in first_row


def test_forms_tab_shows_counters_in_initial_page(client, tutor_factory, lead_form_factory, lead_factory):
    """Страница вкладки «Формы» сразу рендерит таблицу с количеством заявок."""
    tutor_id = _login(client, tutor_factory, email="leads-forms-tab@example.com")
    form_id = lead_form_factory(tutor_id=tutor_id, name="Форма на странице")
    lead_factory(form_id=form_id, status="new")

    page = client.get("/tutor/leads?tab=forms").text
    assert "Форма на странице" in page
    assert "Создать форму" in page


def test_leads_page_shows_sidebar_item_with_badge_trigger(client, tutor_factory):
    """Пункт «Заявки» в сайдбаре связан со счётчиком и событием lead-saved."""
    _login(client, tutor_factory, email="leads-sidebar@example.com")
    page = client.get("/tutor/leads").text
    start = page.index('<aside class="sidebar"')
    sidebar_html = page[start : page.index("</aside>", start)]
    assert 'href="/tutor/leads"' in sidebar_html
    assert "Заявки" in sidebar_html
    assert "hx-get=\"/tutor/leads/count\"" in sidebar_html
    assert "lead-saved from:body" in sidebar_html
    assert sidebar_html.index("Брони") < sidebar_html.index("Заявки")
    assert "nav-item nav-item--active" in page
