"""Тесты настроек форм: диалог, создание, обновление, ссылка и iframe."""

import re

from app.database import SessionLocal
from app.lead.models.lead_form import LEAD_FIELD_KEYS, LeadForm

PASSWORD = "Секретный-Пароль-1"
HTMX = {"HX-Request": "true"}


def _required_checked(page: str, key: str) -> bool:
    """Отмечен ли чекбокс обязательности поля в разметке диалога."""
    match = re.search(
        rf'name="field_{key}_required"[^>]*>', page, flags=re.DOTALL
    )
    return bool(match and "checked" in match.group(0))


def _login(client, tutor_factory, email="lead-forms@example.com"):
    tutor_id = tutor_factory(name="Формодел", email=email, password=PASSWORD)
    client.post(
        "/tutor/login",
        data={"email": email, "password": PASSWORD},
        follow_redirects=False,
    )
    return tutor_id


def _form_data(
    name="Форма записи",
    *,
    visible=None,
    required=None,
    labels=None,
):
    """Данные диалога формы: по умолчанию валидная конфигурация."""
    visible = visible if visible is not None else set(LEAD_FIELD_KEYS)
    required = required if required is not None else {"student_name", "student_phone"}
    labels = labels or {}
    data = {"name": name}
    for key in LEAD_FIELD_KEYS:
        if key in visible:
            data[f"field_{key}_visible"] = "on"
        if key in required:
            data[f"field_{key}_required"] = "on"
        data[f"field_{key}_label"] = labels.get(key, "")
    return data


def test_new_form_dialog_has_seven_fields_in_order_and_defaults(
    client, tutor_factory
):
    """Диалог новой формы: семь полей по порядку, видимость и обязательность."""
    _login(client, tutor_factory, email="form-dialog@example.com")
    response = client.get("/tutor/leads/forms/new")
    assert response.status_code == 200
    text = response.text
    assert "Новая форма" in text
    assert 'name="name"' in text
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
    for key in LEAD_FIELD_KEYS:
        assert f'name="field_{key}_visible"' in text
        assert f'name="field_{key}_label"' in text
        assert f'name="field_{key}_required"' in text
    # У новой формы студенческие имя и телефон отмечены обязательными.
    assert _required_checked(text, "student_name")
    assert _required_checked(text, "student_phone")
    assert not _required_checked(text, "parent_name")
    assert not _required_checked(text, "email")
    # Ссылки и iframe у новой формы ещё нет.
    assert "Ссылка на форму" not in text


def test_new_form_dialog_requires_session(client):
    """Без сессии диалог формы перенаправляет на вход."""
    response = client.get("/tutor/leads/forms/new", follow_redirects=False)
    assert response.status_code == 303


def test_create_form_via_htmx_returns_edit_dialog_with_link(
    client, tutor_factory
):
    """Создание через htmx оставляет диалог с id, ссылкой и iframe."""
    tutor_id = _login(client, tutor_factory, email="form-create@example.com")
    response = client.post(
        "/tutor/leads/forms",
        data=_form_data("Пробная запись", labels={"student_name": "Имя ребёнка"}),
        headers=HTMX,
    )
    assert response.status_code == 200
    assert response.headers["hx-trigger"] == "lead-saved"
    assert "lead-form-closed" not in response.headers["hx-trigger"]
    assert "Ссылка на форму" in response.text
    assert "HTML-код iframe" in response.text

    with SessionLocal() as session:
        form = session.query(LeadForm).filter(LeadForm.tutor_id == tutor_id).one()
        assert form.name == "Пробная запись"
        labels = {item["key"]: item for item in form.fields}
        assert labels["student_name"]["label"] == "Имя ребёнка"
        assert labels["student_name"]["required"] is True
        assert labels["parent_name"]["visible"] is True
        assert labels["parent_name"]["required"] is False

    assert f"http://testserver/f/{form.id}" in response.text
    assert response.text.count(f"/tutor/leads/forms/{form.id}") >= 1


def test_create_form_without_htmx_redirects(client, tutor_factory):
    """Без htmx успешное создание отвечает 303 на вкладку форм."""
    _login(client, tutor_factory, email="form-redirect@example.com")
    response = client.post(
        "/tutor/leads/forms", data=_form_data(), follow_redirects=False
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/tutor/leads?tab=forms"


def test_create_form_validation_keeps_values_and_shows_errors(
    client, tutor_factory
):
    """Ошибки названия и конфигурации возвращают диалог с введёнными данными."""
    tutor_id = _login(client, tutor_factory, email="form-errors@example.com")

    no_name = client.post(
        "/tutor/leads/forms",
        data=_form_data("   "),
        headers=HTMX,
    )
    assert no_name.status_code == 200
    assert "Укажите название формы." in no_name.text
    assert "Ссылка на форму" not in no_name.text

    all_hidden = client.post(
        "/tutor/leads/forms",
        data=_form_data("Скрытая", visible=set(), required=set()),
        headers=HTMX,
    )
    assert "Сделайте видимым хотя бы одно поле." in all_hidden.text
    assert "Отметьте хотя бы одно обязательное поле." in all_hidden.text
    assert 'value="Скрытая"' in all_hidden.text

    no_required = client.post(
        "/tutor/leads/forms",
        data=_form_data("Без обязательных", required=set()),
        headers=HTMX,
    )
    assert "Отметьте хотя бы одно обязательное поле." in no_required.text
    assert 'value="Без обязательных"' in no_required.text
    assert "Ссылка на форму" not in no_required.text

    with SessionLocal() as session:
        assert session.query(LeadForm).filter(LeadForm.tutor_id == tutor_id).count() == 0


def test_hidden_field_required_is_reset_on_server(client, tutor_factory):
    """Форма пришла с required у скрытого поля — сервер сбрасывает флаг."""
    tutor_id = _login(client, tutor_factory, email="form-hidden-required@example.com")
    data = _form_data(
        "Скрытое обязательное",
        visible=set(LEAD_FIELD_KEYS) - {"student_name"},
        required={"student_name", "student_phone"},
    )
    # field_student_name_required отправлен, а visible — нет.
    client.post("/tutor/leads/forms", data=data, headers=HTMX)

    with SessionLocal() as session:
        form = session.query(LeadForm).filter(LeadForm.tutor_id == tutor_id).one()
        fields = {item["key"]: item for item in form.fields}
        assert fields["student_name"]["visible"] is False
        assert fields["student_name"]["required"] is False


def test_edit_dialog_shows_saved_values_and_link(client, tutor_factory, lead_form_factory):
    """Диалог правки показывает сохранённые подписи и ссылку."""
    tutor_id = _login(client, tutor_factory, email="form-edit-dialog@example.com")
    form_id = lead_form_factory(tutor_id=tutor_id, name="Старая форма")

    response = client.get(f"/tutor/leads/forms/{form_id}/edit")
    assert response.status_code == 200
    assert 'value="Старая форма"' in response.text
    assert f"http://testserver/f/{form_id}" in response.text
    assert "HTML-код iframe" in response.text


def test_update_form_via_htmx_closes_dialog_and_updates_table(
    client, tutor_factory, lead_form_factory
):
    """Обновление закрывает диалог событиями и сохраняет настройки."""
    tutor_id = _login(client, tutor_factory, email="form-update@example.com")
    form_id = lead_form_factory(tutor_id=tutor_id, name="Старая форма")

    response = client.post(
        f"/tutor/leads/forms/{form_id}",
        data=_form_data(
            "Новая форма",
            visible={"student_name", "email"},
            required={"student_name"},
            labels={"student_name": "Имя", "email": "Почта для связи"},
        ),
        headers=HTMX,
    )
    assert response.status_code == 200
    assert response.text == ""
    assert response.headers["hx-trigger"] == "lead-saved, lead-form-closed"
    assert response.headers["hx-reswap"] == "none"

    with SessionLocal() as session:
        form = session.get(LeadForm, form_id)
        assert form.name == "Новая форма"
        fields = {item["key"]: item for item in form.fields}
        assert fields["student_name"]["label"] == "Имя"
        assert fields["student_name"]["required"] is True
        assert fields["email"]["visible"] is True
        assert fields["parent_name"]["visible"] is False
        assert fields["parent_name"]["required"] is False


def test_update_form_without_htmx_redirects(
    client, tutor_factory, lead_form_factory
):
    """Без htmx правка формы отвечает 303 на вкладку форм."""
    tutor_id = _login(client, tutor_factory, email="form-update-redirect@example.com")
    form_id = lead_form_factory(tutor_id=tutor_id)
    response = client.post(
        f"/tutor/leads/forms/{form_id}",
        data=_form_data("Обновлённая"),
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/tutor/leads?tab=forms"
    assert tutor_id


def test_update_form_validation_keeps_link_and_errors(
    client, tutor_factory, lead_form_factory
):
    """При ошибке правки диалог остаётся с введёнными значениями и ссылкой."""
    tutor_id = _login(client, tutor_factory, email="form-update-errors@example.com")
    form_id = lead_form_factory(tutor_id=tutor_id, name="Старая форма")

    response = client.post(
        f"/tutor/leads/forms/{form_id}",
        data=_form_data("", labels={"student_name": "Черновик"}),
        headers=HTMX,
    )
    assert response.status_code == 200
    assert "Укажите название формы." in response.text
    assert 'value="Черновик"' in response.text
    assert f"http://testserver/f/{form_id}" in response.text

    with SessionLocal() as session:
        assert session.get(LeadForm, form_id).name == "Старая форма"


def test_creates_unlimited_forms_and_does_not_auto_create_default(
    client, tutor_factory, lead_form_factory
):
    """Формы создаются сколько угодно, форма по умолчанию не появляется сама."""
    tutor_id = _login(client, tutor_factory, email="form-many@example.com")
    forms_page = client.get("/tutor/leads?tab=forms")
    assert "Форм пока нет" in forms_page.text

    for index in range(3):
        client.post(
            "/tutor/leads/forms",
            data=_form_data(f"Форма {index}"),
            headers=HTMX,
        )

    with SessionLocal() as session:
        assert session.query(LeadForm).filter(LeadForm.tutor_id == tutor_id).count() == 3
