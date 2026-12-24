"""Тесты создания ученика из заявки через HTTP."""

from app.database import SessionLocal
from app.lead.models.lead import Lead
from app.student.models.contact import Contact
from app.student.models.student import Student
from app.student.models.student_contact import StudentContact

PASSWORD = "Секретный-Пароль-1"
HTMX = {"HX-Request": "true"}


def _setup(client, tutor_factory, lead_form_factory, lead_factory, email):
    """Репетитор с заявкой; возвращает `(tutor_id, lead_id)`."""
    tutor_id = tutor_factory(email=email, password=PASSWORD)
    form_id = lead_form_factory(tutor_id=tutor_id)
    lead_id = lead_factory(
        form_id=form_id,
        comment="Позвонить вечером",
        fields=[
            {"key": "student_name", "label": "Имя ученика", "value": "Маша"},
            {
                "key": "student_phone",
                "label": "Телефон ученика",
                "value": "+7 999 000-00-00",
            },
            {"key": "email", "label": "Почта", "value": "masha@example.com"},
            {"key": "parent_name", "label": "Имя родителя", "value": "Ольга"},
            {
                "key": "parent_phone",
                "label": "Телефон родителя",
                "value": "+7 111 222-33-44",
            },
        ],
    )
    client.post(
        "/tutor/login",
        data={"email": email, "password": PASSWORD},
        follow_redirects=False,
    )
    return tutor_id, lead_id


def _student_data(lead_id, **overrides):
    data = {
        "lead_id": lead_id,
        "first_name": "Маша",
        "kind": "child",
        "phone": "+7 999 000-00-00",
        "email": "masha@example.com",
        "notes": "Комментарий: Позвонить вечером",
        "contact_rows": "1",
        "contact_id_0": "",
        "contact_full_name_0": "Ольга",
        "contact_phone_0": "+7 111 222-33-44",
        "contact_relation_0": "родитель",
    }
    data.update(overrides)
    return data


def test_create_student_from_lead_via_htmx_redirects_to_student_card(
    client, tutor_factory, lead_form_factory, lead_factory
):
    """Ученик и контакт созданы, заявка обработана, htmx получает HX-Redirect."""
    tutor_id, lead_id = _setup(
        client, tutor_factory, lead_form_factory, lead_factory, "lead-student@example.com"
    )

    response = client.post(
        "/tutor/students", data=_student_data(lead_id), headers=HTMX
    )
    assert response.status_code == 200
    assert response.text == ""

    with SessionLocal() as session:
        student = session.query(Student).filter(Student.tutor_id == tutor_id).one()
        assert student.first_name == "Маша"
        assert student.phone == "+7 999 000-00-00"
        assert student.email == "masha@example.com"
        assert "Комментарий: Позвонить вечером" in student.notes

        contact = session.query(Contact).filter(Contact.tutor_id == tutor_id).one()
        assert contact.full_name == "Ольга"
        assert contact.phone == "+7 111 222-33-44"
        link = session.query(StudentContact).filter_by(student_id=student.id).one()
        assert link.contact_id == contact.id
        assert link.relation == "родитель"

        lead = session.get(Lead, lead_id)
        assert lead.status == "processed"
        assert lead.student_id == student.id

    assert response.headers["hx-redirect"] == f"/tutor/students/{student.id}"
    assert response.headers["hx-trigger"] == "lead-saved"


def test_create_student_from_lead_without_htmx_redirects_303(
    client, tutor_factory, lead_form_factory, lead_factory
):
    """Без htmx после создания ученика — 303 на карточку ученика."""
    _tutor_id, lead_id = _setup(
        client, tutor_factory, lead_form_factory, lead_factory, "lead-student-303@example.com"
    )
    response = client.post(
        "/tutor/students",
        data=_student_data(lead_id),
        follow_redirects=False,
    )
    assert response.status_code == 303
    with SessionLocal() as session:
        student = session.query(Student).one()
        assert response.headers["location"] == f"/tutor/students/{student.id}"
        assert session.get(Lead, lead_id).student_id == student.id


def test_validation_error_keeps_lead_unchanged_and_shows_errors(
    client, tutor_factory, lead_form_factory, lead_factory
):
    """Ошибка формы ученика: ученик не создан, заявка не изменена, ошибки видны."""
    tutor_id, lead_id = _setup(
        client, tutor_factory, lead_form_factory, lead_factory, "lead-student-error@example.com"
    )
    response = client.post(
        "/tutor/students",
        data=_student_data(lead_id, first_name="   "),
        headers=HTMX,
    )
    assert response.status_code == 200
    assert "Укажите имя ученика." in response.text
    assert f'name="lead_id" value="{lead_id}"' in response.text
    assert "Комментарий: Позвонить вечером" in response.text
    assert "Ольга" in response.text

    with SessionLocal() as session:
        assert session.query(Student).filter(Student.tutor_id == tutor_id).count() == 0
        lead = session.get(Lead, lead_id)
        assert lead.status == "new"
        assert lead.student_id is None


def test_duplicate_student_for_linked_lead_is_rejected(
    client, tutor_factory, lead_form_factory, lead_factory
):
    """Повторное создание ученика по связанной заявке отклоняется."""
    tutor_id, lead_id = _setup(
        client, tutor_factory, lead_form_factory, lead_factory, "lead-student-dup@example.com"
    )
    first = client.post("/tutor/students", data=_student_data(lead_id), headers=HTMX)
    assert first.status_code == 200

    with SessionLocal() as session:
        student_id = session.get(Lead, lead_id).student_id

    second = client.post(
        "/tutor/students",
        data=_student_data(lead_id, first_name="Второй"),
        headers=HTMX,
    )
    assert second.status_code == 200
    assert "Ученик по этой заявке уже создан." in second.text
    with SessionLocal() as session:
        assert session.query(Student).filter(Student.tutor_id == tutor_id).count() == 1
        lead = session.get(Lead, lead_id)
        assert lead.student_id == student_id
        assert lead.status == "processed"


def test_competing_saves_create_single_student_and_keep_link(
    client, tutor_factory, lead_form_factory, lead_factory
):
    """Конкурирующие сохранения заявки создают ровно одного ученика.

    Две независимые сессии обе прочитали `student_id = NULL`; первая
    атомарно связывает заявку и коммитит, вторая получает отказ условного
    `UPDATE` и откатывает созданного ученика с контактом.
    """
    from app.lead.services.access import get_owned_lead
    from app.lead.services.lead_writer import attach_student
    from app.student.services.student_form import (
        parse_contact_rows,
        parse_student_form,
    )
    from app.student.services.student_writer import create_student

    tutor_id, lead_id = _setup(
        client,
        tutor_factory,
        lead_form_factory,
        lead_factory,
        "lead-student-race@example.com",
    )
    form_data = _student_data(lead_id)
    data, errors = parse_student_form(form_data)
    assert not errors
    rows = parse_contact_rows(form_data)

    with SessionLocal() as first, SessionLocal() as second:
        lead_first = get_owned_lead(first, lead_id, tutor_id)
        lead_second = get_owned_lead(second, lead_id, tutor_id)
        assert lead_first.student_id is None
        assert lead_second.student_id is None

        student_first, errors_first = create_student(
            first, tutor_id, data, rows, commit=False
        )
        assert errors_first == []
        assert attach_student(first, lead_id, student_first.id) is True
        first.commit()

        student_second, errors_second = create_student(
            second, tutor_id, data, rows, commit=False
        )
        assert errors_second == []
        assert attach_student(second, lead_id, student_second.id) is False
        second.rollback()

    with SessionLocal() as session:
        students = session.query(Student).filter(Student.tutor_id == tutor_id).all()
        assert [student.id for student in students] == [student_first.id]
        assert session.query(Contact).filter(Contact.tutor_id == tutor_id).count() == 1
        lead = session.get(Lead, lead_id)
        assert lead.student_id == student_first.id
        assert lead.status == "processed"


def test_regular_student_creation_without_lead_id_is_unchanged(
    client, tutor_factory
):
    """Обычное создание ученика без `lead_id` возвращает карточку в сетку."""
    tutor_id = tutor_factory(email="regular-student@example.com", password=PASSWORD)
    client.post(
        "/tutor/login",
        data={"email": "regular-student@example.com", "password": PASSWORD},
        follow_redirects=False,
    )
    response = client.post(
        "/tutor/students",
        data={"first_name": "Петя", "kind": "child"},
        headers=HTMX,
    )
    assert response.status_code == 200
    assert response.headers["hx-retarget"] == "#students-grid"
    assert response.headers["hx-reswap"] == "afterbegin"
    assert response.headers["hx-trigger"] == "student-saved"
    assert "hx-redirect" not in response.headers
    with SessionLocal() as session:
        assert session.query(Student).filter(Student.tutor_id == tutor_id).count() == 1
