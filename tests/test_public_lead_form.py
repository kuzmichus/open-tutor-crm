"""Тесты публичной формы заявки: рендер, валидация, снимок, лимит."""

from app.database import SessionLocal
from app.lead.models.lead import Lead
from app.lead.models.lead_attempt import LEAD_ATTEMPT_LIMIT, LeadAttempt
from app.lead.services.fields import normalize_fields
from app.lead.services.rate_limit import RATE_LIMITED_MESSAGE

BASE_FIELDS = {
    "student_name": "Маша",
    "student_phone": "+7 999 000-00-00",
    "email": "masha@example.com",
    "messenger": "Telegram",
    "call_time": "вечером",
}


def _public_fields(**overrides):
    """Конфигурация формы: скрыть или переименовать поля по надобности."""
    fields = normalize_fields(None)
    result = []
    for item in fields:
        change = overrides.get(item["key"], {})
        result.append({**item, **change})
    return result


def test_public_form_opens_without_session(client, tutor_factory, lead_form_factory):
    """Форма открывается без входа: название, преподаватель, поля и кнопка."""
    tutor_id = tutor_factory(name="Публичный Преподаватель")
    form_id = lead_form_factory(tutor_id=tutor_id, name="Заявка на пробный урок")

    response = client.get(f"/f/{form_id}")
    assert response.status_code == 200
    text = response.text
    assert "Заявка на пробный урок" in text
    assert "Преподаватель: Публичный Преподаватель" in text
    assert "Отправить" in text
    assert 'class="sidebar"' not in text
    # Поля идут в порядке ТЗ.
    labels = [
        "Имя ученика",
        "Имя родителя",
        "Телефон ученика",
        "Телефон родителя",
        "Почта",
        "Удобное время для созвона",
        "Предпочитаемый мессенджер",
    ]
    positions = [text.index(label) for label in labels]
    assert positions == sorted(positions)
    # Телефоны — tel, почта — email, остальные текстовые.
    assert 'type="tel"' in text
    assert 'type="email"' in text
    # Поля внутреннего комментария на публичной странице нет.
    assert 'name="comment"' not in text
    assert 'for="lead-comment"' not in text


def test_unknown_public_form_is_404(client):
    """Неизвестный идентификатор формы — 404."""
    response = client.get("/f/00000000-0000-0000-0000-000000000000")
    assert response.status_code == 404


def test_hidden_fields_are_not_shown_and_renamed_label_is_used(
    client, tutor_factory, lead_form_factory
):
    """Скрытые поля не рендерятся, переименованное показывается с новой подписью."""
    tutor_id = tutor_factory()
    form_id = lead_form_factory(
        tutor_id=tutor_id,
        fields=_public_fields(
            parent_name={"visible": False},
            parent_phone={"visible": False},
            student_name={"label": "Имя ребёнка"},
        ),
    )

    text = client.get(f"/f/{form_id}").text
    assert "Имя ребёнка" in text
    assert 'name="student_name"' in text
    assert "Имя родителя" not in text
    assert "Телефон родителя" not in text
    assert 'name="parent_name"' not in text
    assert 'name="parent_phone"' not in text


def test_validation_error_keeps_values_and_does_not_create_lead(
    client, tutor_factory, lead_form_factory
):
    """Пустое обязательное поле — ошибка, значения сохранены, заявки нет."""
    tutor_id = tutor_factory()
    form_id = lead_form_factory(tutor_id=tutor_id)

    response = client.post(
        f"/f/{form_id}/submit",
        data={"student_phone": "+7 999 000-00-00", "email": "masha@example.com"},
    )
    assert response.status_code == 200
    assert "Заполните поле «Имя ученика»." in response.text
    assert "+7 999 000-00-00" in response.text
    assert "masha@example.com" in response.text
    assert "Заявка отправлена!" not in response.text

    with SessionLocal() as session:
        assert session.query(Lead).count() == 0


def test_invalid_email_is_rejected(client, tutor_factory, lead_form_factory):
    """Неверный формат почты — ошибка без создания заявки."""
    tutor_id = tutor_factory()
    form_id = lead_form_factory(tutor_id=tutor_id)

    response = client.post(
        f"/f/{form_id}/submit",
        data={
            "student_name": "Маша",
            "student_phone": "+7 999 000-00-00",
            "email": "не-email",
        },
    )
    assert response.status_code == 200
    assert "укажите корректный email" in response.text
    with SessionLocal() as session:
        assert session.query(Lead).count() == 0


def test_successful_submit_creates_new_lead_with_visible_snapshot(
    client, tutor_factory, lead_form_factory
):
    """Успешная отправка создаёт заявку `new` со снимком видимых полей."""
    tutor_id = tutor_factory()
    form_id = lead_form_factory(
        tutor_id=tutor_id,
        fields=_public_fields(parent_name={"visible": False}),
    )

    response = client.post(
        f"/f/{form_id}/submit",
        data={**BASE_FIELDS, "parent_name": "Скрытое имя"},
    )
    assert response.status_code == 200
    assert "Заявка отправлена!" in response.text
    assert "Заявка на пробный урок" not in response.text

    with SessionLocal() as session:
        lead = session.query(Lead).filter(Lead.form_id == form_id).one()
        assert lead.status == "new"
        assert lead.form_id == form_id
        assert lead.created_at is not None
        assert lead.comment is None
        snapshot = {item["key"]: item for item in lead.fields}
        assert set(snapshot) == {
            "student_name",
            "student_phone",
            "parent_phone",
            "email",
            "call_time",
            "messenger",
        }
        assert snapshot["student_name"] == {
            "key": "student_name",
            "label": "Имя ученика",
            "value": "Маша",
        }
        assert snapshot["messenger"]["value"] == "Telegram"
        assert "parent_name" not in snapshot


def test_hidden_submitted_field_does_not_enter_lead(
    client, tutor_factory, lead_form_factory
):
    """Значение скрытого поля, присланное в запросе, в заявку не попадает."""
    tutor_id = tutor_factory()
    form_id = lead_form_factory(
        tutor_id=tutor_id,
        fields=_public_fields(parent_phone={"visible": False}),
    )
    response = client.post(
        f"/f/{form_id}/submit",
        data={**BASE_FIELDS, "parent_phone": "+7 123 456-78-90"},
    )
    assert response.status_code == 200
    with SessionLocal() as session:
        lead = session.query(Lead).filter(Lead.form_id == form_id).one()
        keys = {item["key"] for item in lead.fields}
        assert "parent_phone" not in keys
        assert all("+7 123" not in item["value"] for item in lead.fields)


def test_optional_empty_field_is_allowed(client, tutor_factory, lead_form_factory):
    """Пустое необязательное поле не мешает созданию заявки."""
    tutor_id = tutor_factory()
    form_id = lead_form_factory(tutor_id=tutor_id)
    response = client.post(
        f"/f/{form_id}/submit",
        data={"student_name": "Маша", "student_phone": "+7 999 000-00-00"},
    )
    assert response.status_code == 200
    assert "Заявка отправлена!" in response.text
    with SessionLocal() as session:
        assert session.query(Lead).filter(Lead.form_id == form_id).count() == 1


def test_snapshot_label_and_hidden_field_survive_form_edits(
    client, tutor_factory, lead_form_factory
):
    """Правка формы не меняет снимок уже полученной заявки."""
    password = "Секретный-Пароль-1"
    tutor_id = tutor_factory(email="snapshot-lead@example.com", password=password)
    form_id = lead_form_factory(tutor_id=tutor_id)
    client.post(
        f"/f/{form_id}/submit",
        data={"student_name": "Маша", "student_phone": "+7 999 000-00-00"},
    )

    from app.lead.models.lead_form import LeadForm
    from app.lead.services.form_writer import update_form

    with SessionLocal() as session:
        form = session.get(LeadForm, form_id)
        update_form(
            session,
            form,
            form.name,
            _public_fields(
                student_name={"label": "Имя ребёнка", "visible": False},
                student_phone={"label": "Телефон", "visible": True},
            ),
        )
        lead = session.query(Lead).filter(Lead.form_id == form_id).one()
        lead_id = lead.id
        snapshot = {item["key"]: item for item in lead.fields}
        assert snapshot["student_name"]["label"] == "Имя ученика"
        assert snapshot["student_name"]["value"] == "Маша"
        # Переименование затронуло только будущие заявки.
        assert snapshot["student_phone"]["label"] == "Телефон ученика"

    # Карточка по-прежнему показывает старое значение и подпись скрытого поля.
    client.post(
        "/tutor/login",
        data={"email": "snapshot-lead@example.com", "password": password},
        follow_redirects=False,
    )
    card = client.get(f"/tutor/leads/{lead_id}").text
    assert "Имя ученика" in card
    assert "Маша" in card
    assert "Имя ребёнка" not in card
    assert "Телефон ученика" in card


def test_rate_limit_blocks_extra_submissions(client, tutor_factory, lead_form_factory):
    """После исчерпания лимита новая заявка отклоняется без создания."""
    tutor_id = tutor_factory()
    form_id = lead_form_factory(tutor_id=tutor_id)
    for _ in range(LEAD_ATTEMPT_LIMIT):
        response = client.post(
            f"/f/{form_id}/submit",
            data={"student_name": "Маша", "student_phone": "+7 999 000-00-00"},
        )
        assert "Заявка отправлена!" in response.text

    blocked = client.post(
        f"/f/{form_id}/submit",
        data={"student_name": "Маша", "student_phone": "+7 999 000-00-00"},
    )
    assert blocked.status_code == 200
    assert RATE_LIMITED_MESSAGE in blocked.text
    assert "Заявка отправлена!" not in blocked.text
    with SessionLocal() as session:
        assert session.query(Lead).filter(Lead.form_id == form_id).count() == LEAD_ATTEMPT_LIMIT


def test_failed_validation_does_not_consume_rate_limit(
    client, tutor_factory, lead_form_factory
):
    """Ошибки валидации не увеличивают счётчик лимита."""
    tutor_id = tutor_factory()
    form_id = lead_form_factory(tutor_id=tutor_id)
    for _ in range(LEAD_ATTEMPT_LIMIT + 2):
        response = client.post(
            f"/f/{form_id}/submit",
            data={"student_phone": "+7 999 000-00-00"},
        )
        assert "Заполните поле «Имя ученика»." in response.text

    with SessionLocal() as session:
        assert session.query(LeadAttempt).count() == 0

    ok = client.post(
        f"/f/{form_id}/submit",
        data={"student_name": "Маша", "student_phone": "+7 999 000-00-00"},
    )
    assert "Заявка отправлена!" in ok.text


def test_user_agent_rotation_does_not_reset_rate_limit(
    client, tutor_factory, lead_form_factory
):
    """Смена User-Agent не обходит лимит: ключ строится по адресу сокета."""
    tutor_id = tutor_factory()
    form_id = lead_form_factory(tutor_id=tutor_id)
    for index in range(LEAD_ATTEMPT_LIMIT):
        client.post(
            f"/f/{form_id}/submit",
            data={"student_name": "Маша", "student_phone": "+7 999 000-00-00"},
            headers={"User-Agent": f"agent-{index}"},
        )
    blocked = client.post(
        f"/f/{form_id}/submit",
        data={"student_name": "Маша", "student_phone": "+7 999 000-00-00"},
        headers={"User-Agent": "completely-different-agent"},
    )
    assert RATE_LIMITED_MESSAGE in blocked.text
    with SessionLocal() as session:
        assert session.query(Lead).filter(Lead.form_id == form_id).count() == LEAD_ATTEMPT_LIMIT


def test_public_form_does_not_reveal_other_students_data(
    client, tutor_factory, lead_form_factory, student_factory, contact_factory, lead_factory
):
    """Публичная страница не раскрывает учеников, заявки и контакты репетитора."""
    tutor_id = tutor_factory(name="Открытый Преподаватель")
    student_factory(
        tutor_id=tutor_id,
        first_name="Секретный Ученик",
        notes="Личная заметка преподавателя",
    )
    contact_factory(
        tutor_id=tutor_id,
        full_name="Секретный Родитель",
        phone="+7 000 111-22-33",
    )
    lead_factory(
        form_id=lead_form_factory(tutor_id=tutor_id, name="Форма с заявкой"),
        fields=[
            {"key": "student_name", "label": "Имя ученика", "value": "Другая Заявка"},
        ],
        comment="Внутренний комментарий",
    )
    form_id = lead_form_factory(tutor_id=tutor_id, name="Чистая форма")

    text = client.get(f"/f/{form_id}").text
    for secret in (
        "Секретный Ученик",
        "Личная заметка преподавателя",
        "Секретный Родитель",
        "+7 000 111-22-33",
        "Другая Заявка",
        "Внутренний комментарий",
    ):
        assert secret not in text
    assert "Открытый Преподаватель" in text
