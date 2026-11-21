"""Retention: очистка истёкших сессий и ключей восстановления (cron).

Аудит run-1 (low): истёкшие `tutor_sessions`, погашенные и истёкшие ключи
сброса, истёкшие сессии кабинетов раньше не удалялись никогда — таблицы
росли бессрочно. Задания `tutor.retention` и `cabinet.retention` удаляют
протухшие строки и не трогают действующие; идемпотентность — второй прогон
ничего не меняет.
"""

from datetime import timedelta

from sqlalchemy import select

from app.cabinet.models.contact_session import ContactSession
from app.cabinet.models.session import StudentSession
from app.cabinet.services.contact_sessions import (
    create_session as create_contact_session,
)
from app.cabinet.services.retention import cleanup_expired as cleanup_cabinet
from app.cabinet.services.sessions import create_session as create_student_session
from app.database import SessionLocal
from app.tutor.models.password_reset_token import PasswordResetToken
from app.tutor.models.tutor_session import TutorSession
from app.tutor.services.clock import utcnow
from app.tutor.services.password_reset import PasswordResetService
from app.tutor.services.retention import cleanup_expired as cleanup_tutor
from app.tutor.services.sessions import SessionService


def _expired(days: int):
    return utcnow() - timedelta(days=days)


def test_tutor_retention_deletes_expired_sessions_and_tokens(tutor_factory):
    """Истёкшие сессии и погашенные/истёкшие ключи удалены, живые — нет."""
    tutor_id = tutor_factory()
    service = SessionService()
    with SessionLocal() as db:
        service.create(db, tutor_id)
    with SessionLocal() as db:
        service.create(db, tutor_id)
    # Одна сессия становится истёкшей.
    with SessionLocal() as db:
        row = db.scalars(select(TutorSession)).first()
        row.expires_at = _expired(8)
        db.commit()

    reset = PasswordResetService()
    for _ in range(3):
        with SessionLocal() as db:
            reset.create(db, tutor_id)
    # Один ключ истёк, другой погашен, третий живой.
    with SessionLocal() as db:
        rows = db.scalars(select(PasswordResetToken)).all()
        rows[0].expires_at = _expired(2)
        rows[1].used_at = utcnow()
        db.commit()

    with SessionLocal() as db:
        assert cleanup_tutor(db) == 3  # 1 сессия + 2 ключа
        # Коммит делает runner cron; в тесте роль runner'а — тест.
        db.commit()

    with SessionLocal() as db:
        # Остались: одна живая сессия и один живой ключ.
        assert db.query(TutorSession).count() == 1
        assert db.query(PasswordResetToken).count() == 1

    # Идемпотентность: повторный прогон ничего не меняет.
    with SessionLocal() as db:
        assert cleanup_tutor(db) == 0
        db.commit()
    with SessionLocal() as db:
        assert db.query(TutorSession).count() == 1
        assert db.query(PasswordResetToken).count() == 1


def test_cabinet_retention_deletes_expired_sessions(
    student_factory, contact_factory
):
    """Истёкшие сессии ученика и контакта удалены, живые — нет."""
    student_id = student_factory()
    contact_id = contact_factory()
    with SessionLocal() as db:
        create_student_session(db, student_id)
    with SessionLocal() as db:
        create_student_session(db, student_id)
    with SessionLocal() as db:
        row = db.scalars(select(StudentSession)).first()
        row.expires_at = _expired(8)
        db.commit()

    with SessionLocal() as db:
        create_contact_session(db, contact_id)
    with SessionLocal() as db:
        row = db.scalars(select(ContactSession)).one()
        row.expires_at = _expired(8)
        db.commit()

    with SessionLocal() as db:
        assert cleanup_cabinet(db) == 2
        db.commit()  # роль runner'а — тест

    with SessionLocal() as db:
        assert db.query(StudentSession).count() == 1
        assert db.query(ContactSession).count() == 0

    with SessionLocal() as db:
        assert cleanup_cabinet(db) == 0
        db.commit()


def test_retention_tasks_registered_in_cron():
    """Задания retention зарегистрированы в реестре TASKS."""
    from app.common.services.cron import TASKS

    names = [name for name, _ in TASKS]
    assert "tutor.retention" in names
    assert "cabinet.retention" in names
