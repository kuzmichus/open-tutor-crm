"""Тесты карточки заявки: поля, комментарий, статусы и связь с учеником."""

from datetime import UTC, datetime

from app.database import SessionLocal
from app.lead.models.lead import Lead

PASSWORD = "Секретный-Пароль-1"
HTMX = {"HX-Request": "true"}


def _login(client, tutor_factory, email="lead-card@example.com"):
    tutor_id = tutor_factory(name="Карточный", email=email, password=PASSWORD)
    client.post(
        "/tutor/login",
        data={"email": email, "password": PASSWORD},
        follow_redirects=False,
    )
    return tutor_id


def _lead(client, tutor_factory, lead_form_factory, lead_factory, **kwargs):
    tutor_id = _login(client, tutor_factory)
    form_id = lead_form_factory(tutor_id=tutor_id, name="Форма карточки")
    lead_id = lead_factory(form_id=form_id, **kwargs)
    return tutor_id, lead_id, form_id


def test_card_shows_only_filled_fields_in_form_order(
    client, tutor_factory, lead_form_factory, lead_factory
):
    """Карточка показывает заполненные поля с подписью снимка и метаданные."""
    _tutor_id, lead_id, _form_id = _lead(
        client,
        tutor_factory,
        lead_form_factory,
        lead_factory,
        created_at=datetime(2026, 10, 2, 12, 30, tzinfo=UTC),
        fields=[
            {"key": "student_name", "label": "Имя ребёнка", "value": "Маша"},
            {"key": "parent_name", "label": "Имя родителя", "value": ""},
            {"key": "email", "label": "Почта", "value": "masha@example.com"},
        ],
    )

    response = client.get(f"/tutor/leads/{lead_id}")
    assert response.status_code == 200
    text = response.text
    assert "Форма: Форма карточки" in text
    assert "02.10.2026, 12:30" in text
    assert "Новая" in text
    assert "Имя ребёнка" in text
    assert "Маша" in text
    assert "masha@example.com" in text
    # Незаполненная подпись в карточку не попадает.
    assert "Имя родителя" not in text
    assert "Отметить обработанной" in text
    assert "Создать ученика" in text


def test_saving_comment_via_htmx_keeps_card_open_with_confirmation(
    client, tutor_factory, lead_form_factory, lead_factory
):
    """Комментарий сохраняется отдельной кнопкой, карточка шлёт lead-saved."""
    _tutor_id, lead_id, _form_id = _lead(
        client, tutor_factory, lead_form_factory, lead_factory
    )

    response = client.post(
        f"/tutor/leads/{lead_id}/comment",
        data={"comment": "Позвонить вечером"},
        headers=HTMX,
    )
    assert response.status_code == 200
    assert response.headers["hx-trigger"] == "lead-saved"
    assert "Комментарий сохранён." in response.text
    assert "Позвонить вечером" in response.text

    with SessionLocal() as session:
        assert session.get(Lead, lead_id).comment == "Позвонить вечером"


def test_comment_without_htmx_redirects_to_leads(
    client, tutor_factory, lead_form_factory, lead_factory
):
    """Без htmx сохранение комментария отвечает 303 на страницу заявок."""
    _tutor_id, lead_id, _form_id = _lead(
        client, tutor_factory, lead_form_factory, lead_factory
    )
    response = client.post(
        f"/tutor/leads/{lead_id}/comment",
        data={"comment": "Обычная форма"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/tutor/leads"


def test_status_actions_via_htmx_update_card_and_trigger_list(
    client, tutor_factory, lead_form_factory, lead_factory
):
    """Статус меняется через htmx, карточка обновляется и шлёт lead-saved."""
    _tutor_id, lead_id, _form_id = _lead(
        client, tutor_factory, lead_form_factory, lead_factory
    )

    processed = client.post(
        f"/tutor/leads/{lead_id}/status",
        data={"action": "mark_processed"},
        headers=HTMX,
    )
    assert processed.status_code == 200
    assert processed.headers["hx-trigger"] == "lead-saved"
    assert "Обработанная" in processed.text
    assert "Вернуть в новые" in processed.text

    with SessionLocal() as session:
        assert session.get(Lead, lead_id).status == "processed"

    returned = client.post(
        f"/tutor/leads/{lead_id}/status",
        data={"action": "mark_new"},
        headers=HTMX,
    )
    assert returned.status_code == 200
    assert returned.headers["hx-trigger"] == "lead-saved"
    assert "Новая" in returned.text
    assert "Отметить обработанной" in returned.text

    with SessionLocal() as session:
        assert session.get(Lead, lead_id).status == "new"


def test_status_without_htmx_redirects(client, tutor_factory, lead_form_factory, lead_factory):
    """Без htmx смена статуса отвечает 303 на страницу заявок."""
    _tutor_id, lead_id, _form_id = _lead(
        client, tutor_factory, lead_form_factory, lead_factory
    )
    response = client.post(
        f"/tutor/leads/{lead_id}/status",
        data={"action": "mark_processed"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/tutor/leads"


def test_unknown_status_action_is_400(client, tutor_factory, lead_form_factory, lead_factory):
    """Неизвестное действие статуса отклоняется, статус не меняется."""
    _tutor_id, lead_id, _form_id = _lead(
        client, tutor_factory, lead_form_factory, lead_factory
    )
    response = client.post(
        f"/tutor/leads/{lead_id}/status",
        data={"action": "archived"},
        headers=HTMX,
    )
    assert response.status_code == 400
    with SessionLocal() as session:
        assert session.get(Lead, lead_id).status == "new"


def test_linked_lead_shows_open_student_and_keeps_link_on_return(
    client, tutor_factory, lead_form_factory, lead_factory, student_factory
):
    """Связанная заявка предлагает открыть ученика; возврат в новые ссылку не рвёт."""
    tutor_id = tutor_factory(name="Связанный", email="lead-linked@example.com", password=PASSWORD)
    student_id = student_factory(tutor_id=tutor_id, first_name="Связанный ученик")
    form_id = lead_form_factory(tutor_id=tutor_id)
    lead_id = lead_factory(form_id=form_id, status="processed", student_id=student_id)
    client.post(
        "/tutor/login",
        data={"email": "lead-linked@example.com", "password": PASSWORD},
        follow_redirects=False,
    )

    card = client.get(f"/tutor/leads/{lead_id}").text
    assert "Открыть ученика" in card
    assert f'href="/tutor/students/{student_id}"' in card
    assert "Создать ученика" not in card

    response = client.post(
        f"/tutor/leads/{lead_id}/status",
        data={"action": "mark_new"},
        headers=HTMX,
    )
    assert response.status_code == 200
    with SessionLocal() as session:
        lead = session.get(Lead, lead_id)
        assert lead.status == "new"
        assert lead.student_id == student_id
    assert "Открыть ученика" in response.text


def test_unknown_lead_card_is_404(client, tutor_factory):
    """Несуществующая заявка — 404."""
    _login(client, tutor_factory, email="lead-missing@example.com")
    response = client.get("/tutor/leads/00000000-0000-0000-0000-000000000000")
    assert response.status_code == 404
