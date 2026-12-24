"""Тесты предзаполнения формы ученика из заявки."""

from app.lead.services.student_prefill import (
    CALL_TIME_PREFIX,
    COMMENT_PREFIX,
    MESSENGER_PREFIX,
    lead_prefill,
    prefill_contact_rows,
    prefill_form,
)


class _Lead:
    """Минимальный объект заявки со снимком полей и комментарием."""

    def __init__(self, fields, comment=None):
        self.fields = fields
        self.comment = comment


def _snapshot(**values):
    """Снимок видимых полей по ключам `values`."""
    return [
        {"key": key, "label": key, "value": value} for key, value in values.items()
    ]


def test_prefill_form_maps_student_fields_and_notes():
    """Имя, телефон, почта и подписанные заметки берутся из заявки."""
    lead = _Lead(
        _snapshot(
            student_name="Маша",
            student_phone="+7 999 000-00-00",
            email="masha@example.com",
            messenger="Telegram",
            call_time="вечером",
        ),
        comment="Позвонить после 18:00",
    )
    form = prefill_form(lead)
    assert form["first_name"] == "Маша"
    assert form["phone"] == "+7 999 000-00-00"
    assert form["email"] == "masha@example.com"
    assert form["notes"] == "\n".join(
        [
            f"{MESSENGER_PREFIX}: Telegram",
            f"{CALL_TIME_PREFIX}: вечером",
            f"{COMMENT_PREFIX}: Позвонить после 18:00",
        ]
    )
    # Остальные поля формы остаются пустыми значениями по умолчанию.
    assert form["last_name"] == ""
    assert form["kind"] == "child"


def test_first_name_falls_back_to_parent_name():
    """При пустом имени ученика подставляется имя родителя."""
    lead = _Lead(_snapshot(parent_name="Ольга", parent_phone="+7 111 222-33-44"))
    form = prefill_form(lead)
    assert form["first_name"] == "Ольга"


def test_notes_skip_empty_parts():
    """Пустые мессенджер/время/комментарий не дают пустых строк."""
    lead = _Lead(_snapshot(messenger="MAX"), comment="  ")
    form = prefill_form(lead)
    assert form["notes"] == f"{MESSENGER_PREFIX}: MAX"


def test_parent_contact_row_with_name_and_phone():
    """Заполненные поля родителя дают строку контакта «родитель»."""
    lead = _Lead(_snapshot(parent_name="Ольга", parent_phone="+7 111 222-33-44"))
    rows = prefill_contact_rows(lead)
    assert len(rows) == 1
    assert rows[0]["full_name"] == "Ольга"
    assert rows[0]["phone"] == "+7 111 222-33-44"
    assert rows[0]["relation"] == "родитель"
    assert rows[0]["contact_id"] == ""


def test_parent_contact_falls_back_to_default_name():
    """При одном телефоне родителя ФИО строки — «Родитель»."""
    lead = _Lead(_snapshot(parent_phone="+7 111 222-33-44"))
    rows = prefill_contact_rows(lead)
    assert len(rows) == 1
    assert rows[0]["full_name"] == "Родитель"
    assert rows[0]["phone"] == "+7 111 222-33-44"


def test_no_parent_fields_no_contact_rows():
    """Без полей родителя строка контакта не создаётся."""
    lead = _Lead(_snapshot(student_name="Маша"))
    assert prefill_contact_rows(lead) == []
    form, rows = lead_prefill(lead)
    assert form["first_name"] == "Маша"
    assert rows == []


def test_new_student_form_prefilled_via_lead_id(
    client, tutor_factory, lead_form_factory, lead_factory
):
    """`GET /tutor/students/new?lead_id=...` отдаёт предзаполненную форму."""
    password = "Секретный-Пароль-1"
    tutor_id = tutor_factory(email="prefill-http@example.com", password=password)
    form_id = lead_form_factory(tutor_id=tutor_id)
    lead_id = lead_factory(
        form_id=form_id,
        comment="Важный комментарий",
        fields=_snapshot(
            student_name="Маша",
            parent_name="Ольга",
            student_phone="+7 999 000-00-00",
            parent_phone="+7 111 222-33-44",
            email="masha@example.com",
            messenger="Telegram",
            call_time="вечером",
        ),
    )
    client.post(
        "/tutor/login",
        data={"email": "prefill-http@example.com", "password": password},
        follow_redirects=False,
    )

    response = client.get(f"/tutor/students/new?lead_id={lead_id}")
    assert response.status_code == 200
    text = response.text
    assert 'value="Маша"' in text
    assert 'value="+7 999 000-00-00"' in text
    assert 'value="masha@example.com"' in text
    assert f'name="lead_id" value="{lead_id}"' in text
    assert 'name="contact_full_name_0" value="Ольга"' in text
    assert 'name="contact_phone_0" value="+7 111 222-33-44"' in text
    assert 'name="contact_relation_0" value="родитель"' in text
    assert "Предпочитаемый мессенджер: Telegram" in text
    assert "Удобное время для созвона: вечером" in text
    assert "Комментарий: Важный комментарий" in text


def test_new_student_form_uses_parent_name_fallback_via_http(
    client, tutor_factory, lead_form_factory, lead_factory
):
    """Через HTTP имя родителя подставляется, когда имя ученика пустое."""
    password = "Секретный-Пароль-1"
    tutor_id = tutor_factory(email="prefill-fallback@example.com", password=password)
    form_id = lead_form_factory(tutor_id=tutor_id)
    lead_id = lead_factory(
        form_id=form_id,
        fields=_snapshot(parent_name="Ольга", parent_phone="+7 111 222-33-44"),
    )
    client.post(
        "/tutor/login",
        data={"email": "prefill-fallback@example.com", "password": password},
        follow_redirects=False,
    )

    text = client.get(f"/tutor/students/new?lead_id={lead_id}").text
    assert 'id="student-first-name"' in text
    assert 'value="Ольга"' in text
    assert 'name="contact_full_name_0" value="Ольга"' in text


def test_regular_new_student_form_has_empty_lead_id(client, tutor_factory):
    """Обычное создание ученика не меняется: скрытое `lead_id` пустое."""
    password = "Секретный-Пароль-1"
    tutor_factory(email="prefill-regular@example.com", password=password)
    client.post(
        "/tutor/login",
        data={"email": "prefill-regular@example.com", "password": password},
        follow_redirects=False,
    )
    text = client.get("/tutor/students/new").text
    assert 'name="lead_id" value=""' in text
    assert 'value="Ольга"' not in text
