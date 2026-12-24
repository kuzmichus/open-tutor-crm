"""Тесты изоляции заявок и форм по репетитору и требованию сессии."""

from app.database import SessionLocal
from app.lead.models.lead import Lead
from app.lead.models.lead_form import LeadForm
from app.student.models.student import Student

PASSWORD = "Секретный-Пароль-1"
HTMX = {"HX-Request": "true"}


def _make_tutor(client, tutor_factory, email):
    """Создаёт репетитора с паролем и входит под ним; возвращает id."""
    tutor_id = tutor_factory(name=email.split("@")[0], email=email, password=PASSWORD)
    client.post(
        "/tutor/login",
        data={"email": email, "password": PASSWORD},
        follow_redirects=False,
    )
    return tutor_id


def _login_existing(client, email):
    """Вход под уже созданным репетитором."""
    client.post(
        "/tutor/login",
        data={"email": email, "password": PASSWORD},
        follow_redirects=False,
    )


def test_cabinet_endpoints_require_session(
    client, lead_form_factory, lead_factory
):
    """Все кабинетные адреса заявок без сессии отвечают 303 на вход."""
    form_id = lead_form_factory()
    lead_id = lead_factory(form_id=form_id)
    checks = [
        ("GET", "/tutor/leads", None),
        ("GET", "/tutor/leads/list", None),
        ("GET", "/tutor/leads/count", None),
        ("GET", "/tutor/leads/forms", None),
        ("GET", "/tutor/leads/forms/new", None),
        ("GET", f"/tutor/leads/forms/{form_id}/edit", None),
        ("POST", "/tutor/leads/forms", {"name": "Форма"}),
        ("POST", f"/tutor/leads/forms/{form_id}", {"name": "Форма"}),
        ("GET", f"/tutor/leads/{lead_id}", None),
        ("POST", f"/tutor/leads/{lead_id}/comment", {"comment": "x"}),
        ("POST", f"/tutor/leads/{lead_id}/status", {"action": "mark_processed"}),
    ]
    for method, url, data in checks:
        response = client.request(
            method, url, data=data, follow_redirects=False
        )
        assert response.status_code == 303, (method, url)
        assert response.headers["location"] == "/tutor/login", (method, url)


def test_foreign_lead_card_and_actions_are_404(
    client, tutor_factory, lead_form_factory, lead_factory
):
    """Чужая заявка неотличима от несуществующей: 404 на все действия."""
    owner_id = _make_tutor(client, tutor_factory, "owner-lead@example.com")
    foreign_form = lead_form_factory(tutor_id=owner_id)
    foreign_lead = lead_factory(
        form_id=foreign_form,
        comment="Чужой секрет",
        fields=[{"key": "student_name", "label": "Имя", "value": "Чужой ученик"}],
    )

    _make_tutor(client, tutor_factory, "intruder-lead@example.com")
    card = client.get(f"/tutor/leads/{foreign_lead}")
    assert card.status_code == 404
    assert "Чужой секрет" not in card.text
    assert "Чужой ученик" not in card.text

    comment = client.post(
        f"/tutor/leads/{foreign_lead}/comment",
        data={"comment": "Взлом"},
        headers=HTMX,
    )
    assert comment.status_code == 404

    status = client.post(
        f"/tutor/leads/{foreign_lead}/status",
        data={"action": "mark_processed"},
        headers=HTMX,
    )
    assert status.status_code == 404

    with SessionLocal() as session:
        lead = session.get(Lead, foreign_lead)
        assert lead.comment == "Чужой секрет"
        assert lead.status == "new"


def test_foreign_form_edit_and_update_are_404(
    client, tutor_factory, lead_form_factory
):
    """Чужая форма не редактируется и не изменяется через POST."""
    owner_id = _make_tutor(client, tutor_factory, "owner-form@example.com")
    foreign_form = lead_form_factory(tutor_id=owner_id, name="Чужая форма")

    _make_tutor(client, tutor_factory, "intruder-form@example.com")
    dialog = client.get(f"/tutor/leads/forms/{foreign_form}/edit")
    assert dialog.status_code == 404
    assert "Чужая форма" not in dialog.text

    update = client.post(
        f"/tutor/leads/forms/{foreign_form}",
        data={
            "name": "Изменённая",
            "field_student_name_visible": "on",
            "field_student_name_required": "on",
        },
        headers=HTMX,
    )
    assert update.status_code == 404

    with SessionLocal() as session:
        assert session.get(LeadForm, foreign_form).name == "Чужая форма"


def test_lists_counts_and_forms_show_only_own_entities(
    client, tutor_factory, lead_form_factory, lead_factory
):
    """Репетитор A видит только свои формы и заявки, счётчик — только свои."""
    other_id = _make_tutor(client, tutor_factory, "other-isolation@example.com")
    other_form = lead_form_factory(tutor_id=other_id, name="Чужая форма")
    lead_factory(
        form_id=other_form,
        fields=[{"key": "student_name", "label": "Имя", "value": "Чужая заявка"}],
    )
    lead_factory(form_id=other_form, status="new")

    own_id = _make_tutor(client, tutor_factory, "own-isolation@example.com")
    own_form = lead_form_factory(tutor_id=own_id, name="Своя форма")
    lead_factory(
        form_id=own_form,
        fields=[{"key": "student_name", "label": "Имя", "value": "Своя заявка"}],
    )

    page = client.get("/tutor/leads").text
    assert "Своя заявка" in page
    assert "Чужая заявка" not in page
    assert "Чужая форма" not in page
    assert client.get("/tutor/leads/count").text == "1"

    forms = client.get("/tutor/leads/forms").text
    assert "Своя форма" in forms
    assert "Чужая форма" not in forms

    processed = client.get("/tutor/leads/list?status=processed").text
    assert "Чужая заявка" not in processed


def test_student_prefill_with_foreign_lead_is_404(
    client, tutor_factory, lead_form_factory, lead_factory
):
    """Чужой `lead_id` в предзаполнении ученика — 404."""
    owner_id = _make_tutor(client, tutor_factory, "owner-prefill@example.com")
    foreign_form = lead_form_factory(tutor_id=owner_id)
    foreign_lead = lead_factory(form_id=foreign_form)

    _make_tutor(client, tutor_factory, "intruder-prefill@example.com")
    response = client.get(f"/tutor/students/new?lead_id={foreign_lead}")
    assert response.status_code == 404


def test_student_creation_with_foreign_lead_is_404_and_creates_nothing(
    client, tutor_factory, lead_form_factory, lead_factory
):
    """Создание ученика по чужой заявке отклоняется 404 без записи ученика."""
    owner_id = _make_tutor(client, tutor_factory, "owner-student@example.com")
    foreign_form = lead_form_factory(tutor_id=owner_id)
    foreign_lead = lead_factory(form_id=foreign_form)

    intruder_id = _make_tutor(client, tutor_factory, "intruder-student@example.com")
    response = client.post(
        "/tutor/students",
        data={"first_name": "Взломщик", "kind": "child", "lead_id": foreign_lead},
        headers=HTMX,
    )
    assert response.status_code == 404

    with SessionLocal() as session:
        assert session.query(Student).filter(Student.tutor_id == intruder_id).count() == 0
        lead = session.get(Lead, foreign_lead)
        assert lead.status == "new"
        assert lead.student_id is None


def test_public_form_id_does_not_expose_tutor_cabinet(
    client, tutor_factory, lead_form_factory, lead_factory
):
    """Публичная форма без сессии показывает только себя и не даёт чужих данных."""
    owner_id = _make_tutor(client, tutor_factory, "owner-public@example.com")
    form_id = lead_form_factory(tutor_id=owner_id, name="Публичная форма")
    lead_factory(
        form_id=form_id,
        comment="Скрытый комментарий",
        fields=[{"key": "student_name", "label": "Имя", "value": "Скрытый ученик"}],
    )

    client.cookies.clear()
    response = client.get(f"/f/{form_id}")
    assert response.status_code == 200
    assert "Публичная форма" in response.text
    assert "Скрытый ученик" not in response.text
    assert "Скрытый комментарий" not in response.text
    # Кабинетные пути без сессии по-прежнему закрыты.
    cabinet = client.get("/tutor/leads", follow_redirects=False)
    assert cabinet.status_code == 303
    assert cabinet.headers["location"] == "/tutor/login"
