"""Тесты моделей заявок: сохранение, CHECK статуса, каскады и снимок."""

from datetime import UTC, datetime

import pytest

from app.database import SessionLocal
from app.lead.models.lead import Lead
from app.lead.models.lead_attempt import LeadAttempt
from app.lead.models.lead_form import LeadForm


def test_form_defaults_and_lead_snapshot_are_saved(tutor_factory, lead_form_factory):
    """Форма и заявка сохраняются, JSON-снимок читается как список словарей."""
    tutor_id = tutor_factory()
    form_id = lead_form_factory(tutor_id=tutor_id, name="Пробный урок")

    snapshot = [
        {"key": "student_name", "label": "Имя ученика", "value": "Маша"},
    ]
    with SessionLocal() as session:
        lead = Lead(form_id=form_id, fields=snapshot)
        session.add(lead)
        session.commit()
        lead_id = lead.id

    with SessionLocal() as session:
        form = session.get(LeadForm, form_id)
        lead = session.get(Lead, lead_id)
        assert form.name == "Пробный урок"
        assert form.tutor_id == tutor_id
        assert len(form.fields) == 7
        assert lead.status == "new"
        assert lead.created_at is not None
        assert lead.fields == snapshot


def test_lead_status_outside_closed_list_is_rejected(expect_integrity_error):
    """Статус вне закрытого списка не сохраняется в БД."""
    with expect_integrity_error() as session:
        session.add(
            Lead(
                form_id="missing-form",
                status="archived",
                fields=[],
            )
        )


def test_deleting_form_cascades_leads(tutor_factory, lead_form_factory, lead_factory):
    """Удаление формы удаляет её заявки."""
    tutor_id = tutor_factory()
    form_id = lead_form_factory(tutor_id=tutor_id)
    lead_id = lead_factory(form_id=form_id)

    with SessionLocal() as session:
        form = session.get(LeadForm, form_id)
        session.delete(form)
        session.commit()

    with SessionLocal() as session:
        assert session.get(Lead, lead_id) is None


def test_deleting_student_sets_lead_student_id_to_null(
    tutor_factory, lead_form_factory, lead_factory, student_factory
):
    """Удаление ученика сохраняет заявку и обнуляет её `student_id`."""
    from app.student.models.student import Student

    tutor_id = tutor_factory()
    form_id = lead_form_factory(tutor_id=tutor_id)
    student_id = student_factory(tutor_id=tutor_id)
    lead_id = lead_factory(form_id=form_id, student_id=student_id)

    with SessionLocal() as session:
        session.delete(session.get(Student, student_id))
        session.commit()

    with SessionLocal() as session:
        lead = session.get(Lead, lead_id)
        assert lead is not None
        assert lead.student_id is None


def test_lead_attempt_unique_key_and_window(expect_integrity_error):
    """Счётчик попыток уникален по паре «ключ + окно»."""
    window = datetime(2026, 10, 22, 10, 0, tzinfo=UTC)
    with SessionLocal() as session:
        session.add(LeadAttempt(key="a" * 64, window_start=window, count=1))
        session.commit()

    with expect_integrity_error() as session:
        session.add(LeadAttempt(key="a" * 64, window_start=window, count=1))


def test_lead_attempt_repr_is_short():
    """`repr` не раскрывает ключ целиком."""
    attempt = LeadAttempt(
        key="b" * 64,
        window_start=datetime(2026, 10, 22, 10, 0, tzinfo=UTC),
        count=2,
    )
    assert "…" in repr(attempt)
    assert "bbbbbbbbbbbbbbbb" not in repr(attempt)
