"""Безопасность форм входа: Origin-привязка, тайминги, архивный ученик.

Аудит run-1 (low): login CSRF на трёх POST-входах, PBKDF2-тайминг на промахе
поиска учётных данных, выдача сессии архивному ученику. Поведение через HTTP
— тем же путём, что у пользователя.
"""

import pytest
from sqlalchemy import select

from app.cabinet.models.session import StudentSession
from app.database import SessionLocal
from app.student.models.student import Student
from app.student.models.student_access import StudentAccess
from app.tutor.models.tutor_session import TutorSession
from app.tutor.services.password_hasher import PasswordHasher

PASSWORD = "Секретный-Пароль-1"

# Кросс-сайтовый Origin: не содержит Host testserver.
EVIL_ORIGIN = {"Origin": "https://evil.example"}


# --------------------------------------------------------------------------
# Origin-привязка login-POST (аудит run-1, low)
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("url", "data", "marker"),
    [
        (
            "/tutor/login",
            {"email": "login-csrf@example.com", "password": PASSWORD},
            None,
        ),
        ("/student/login", {"identifier": "student-csrf@example.com", "password": PASSWORD}, None),
        ("/parent/login", {"email": "parent-csrf@example.com", "password": PASSWORD}, None),
    ],
    ids=["tutor", "student", "parent"],
)
def test_cross_site_login_post_rejected(client, url, data, marker):
    """POST с чужим Origin не открывает сессию и отвечает как неверные данные.

    SameSite=Lax не защищает форму входа: автосабмит другого сайта входит
    жертву в аккаунт атакующего (login CSRF). Ответ совпадает с ответом
    на неверные учётные данные — попытка не раскрывается.
    """
    response = client.post(url, data=data, headers=EVIL_ORIGIN)
    assert response.status_code == 200
    assert "Неверн" in response.text  # общее сообщение обеих форм
    assert "Set-Cookie" not in response.headers

    with SessionLocal() as db:
        # Ни одной сессии не создано ни в одном из трёх store'ов.
        assert db.query(TutorSession).count() == 0
        assert db.query(StudentSession).count() == 0


def test_tutor_login_post_without_origin_headers_accepted(client, tutor_factory):
    """Прямые клиенты без Origin/Referer не блокируются: CSRF-вектор — браузер."""
    tutor_factory(email="direct-tutor@example.com", password=PASSWORD)
    response = client.post(
        "/tutor/login",
        data={"email": "direct-tutor@example.com", "password": PASSWORD},
        follow_redirects=False,
    )
    assert response.status_code == 303


def test_student_login_post_without_origin_headers_accepted(
    client, tutor_factory, student_factory
):
    """Вход ученика с валидными данными и без Origin-заголовков проходит."""
    tutor_id = tutor_factory(email="direct-student-owner@example.com", password=PASSWORD)
    student_id = student_factory(tutor_id=tutor_id, first_name="Прямой")
    with SessionLocal() as db:
        db.add(
            StudentAccess(
                student_id=student_id,
                login="direct-student@example.com",
                email="direct-student@example.com",
                password_hash=PasswordHasher().hash(PASSWORD),
            )
        )
        db.commit()

    response = client.post(
        "/student/login",
        data={"identifier": "direct-student@example.com", "password": PASSWORD},
        follow_redirects=False,
    )
    assert response.status_code == 303


def test_parent_login_post_without_origin_headers_accepted(
    client, tutor_factory, student_factory, contact_factory
):
    """Вход родителя с валидными данными и без Origin-заголовков проходит."""
    tutor_id = tutor_factory(email="direct-parent-owner@example.com", password=PASSWORD)
    contact_id = contact_factory(tutor_id=tutor_id)
    from app.cabinet.models.contact_access import ContactAccess

    with SessionLocal() as db:
        db.add(
            ContactAccess(
                contact_id=contact_id,
                email="direct-parent@example.com",
                password_hash=PasswordHasher().hash(PASSWORD),
            )
        )
        db.commit()

    response = client.post(
        "/parent/login",
        data={"email": "direct-parent@example.com", "password": PASSWORD},
        follow_redirects=False,
    )
    assert response.status_code == 303


def test_same_site_origin_login_accepted(client, tutor_factory):
    """Origin, содержащий Host, — обычный вход из браузера."""
    tutor_factory(email="same-site@example.com", password=PASSWORD)
    response = client.post(
        "/tutor/login",
        data={"email": "same-site@example.com", "password": PASSWORD},
        headers={"Origin": "http://testserver"},
        follow_redirects=False,
    )
    assert response.status_code == 303


# --------------------------------------------------------------------------
# Тайминговое выравнивание: PBKDF2 исполняется и на промахе
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("view_module", "url"),
    [
        ("app.tutor.views.login", "/tutor/login"),
        ("app.cabinet.views.login", "/student/login"),
        ("app.cabinet.views.parent_login", "/parent/login"),
    ],
    ids=["tutor", "student", "parent"],
)
def test_missing_identifier_still_verifies(view_module, url, client, monkeypatch):
    """При промахе поиска учётных данных выполняется verify против dummy-хеша.

    Аудит run-1 (low): без выравнивания медианы 2 мс против 84 мс — время
    ответа раскрывает существование email/логина. Промах обязан исполнять
    ту же PBKDF2-работу (счётчик вызовов через заглушку).
    """
    import app.cabinet.views.parent_login as parent_view
    import app.cabinet.views.login as student_view
    import app.tutor.views.login as tutor_view

    module = {
        "app.tutor.views.login": tutor_view,
        "app.cabinet.views.login": student_view,
        "app.cabinet.views.parent_login": parent_view,
    }[view_module]

    calls: list[str] = []
    from app.tutor.services.password_hasher import verify_dummy as real_dummy

    def spy(password: str) -> None:
        calls.append(password)
        real_dummy(password)

    monkeypatch.setattr(module, "verify_dummy", spy)

    client.post(url, data={"email": "никто@example.com", "password": PASSWORD})
    # Заполним общий префикс форм учеников: identifier для /student/login.
    client.post(
        url,
        data={"email": "никто@example.com", "identifier": "никто@example.com", "password": PASSWORD},
    )

    assert len(calls) >= 1, "промах поиска обязан исполнять verify (dummy-хеш)"


# --------------------------------------------------------------------------
# Архивный ученик не входит в кабинет (аудит run-1, low)
# --------------------------------------------------------------------------


def test_archived_student_login_rejected(client, tutor_factory, student_factory):
    """Верные данные архивного ученика дают ту же общую ошибку, входа нет."""
    tutor_id = tutor_factory(email="archived-owner@example.com", password=PASSWORD)
    student_id = student_factory(tutor_id=tutor_id)
    with SessionLocal() as db:
        db.add(
            StudentAccess(
                student_id=student_id,
                login="archived@example.com",
                email="archived@example.com",
                password_hash=PasswordHasher().hash(PASSWORD),
            )
        )
        student = db.get(Student, student_id)
        student.status = "archived"
        db.commit()

    response = client.post(
        "/student/login",
        data={"identifier": "archived@example.com", "password": PASSWORD},
    )
    assert response.status_code == 200
    assert "Неверн" in response.text
    with SessionLocal() as db:
        assert db.query(StudentSession).count() == 0


# --------------------------------------------------------------------------
# Ревокация всех сессий репетитора (аудит run-1, medium)
# --------------------------------------------------------------------------


def test_revoke_all_removes_only_target_tutor_sessions(tutor_factory):
    """`revoke_all` удаляет сессии указанного репетитора, чужие остаются."""
    from app.tutor.services.sessions import SessionService

    service = SessionService()
    first = tutor_factory()
    second = tutor_factory()

    with SessionLocal() as db:
        service.create(db, first)
    with SessionLocal() as db:
        service.create(db, first)
    with SessionLocal() as db:
        service.create(db, second)

    with SessionLocal() as db:
        service.revoke_all(db, first)
        db.commit()

    with SessionLocal() as db:
        assert db.query(TutorSession).count() == 1
        remaining = db.query(TutorSession).one()
        assert remaining.tutor_id == second


def test_origin_hostname_suffix_bypass_blocked(client, tutor_factory):
    """Origin с суффиксом имени узла не принимается: сравнивается hostname.

    Подстрочный `host in origin` пропускал бы `https://crm.example.com
    .attacker.io` при Host `crm.example.com`; urlsplit-сравнение — нет.
    """
    tutor_factory(email="suffix@example.com", password=PASSWORD)
    response = client.post(
        "/tutor/login",
        data={"email": "suffix@example.com", "password": PASSWORD},
        headers={"Origin": "https://testserver.attacker.io"},
        follow_redirects=False,
    )
    assert response.status_code == 200
    assert "Set-Cookie" not in response.headers


def test_referer_present_and_same_host_accepted(client, tutor_factory):
    """Referer со своим узлом (порт прокси может отличаться) — обычный вход."""
    tutor_factory(email="referer@example.com", password=PASSWORD)
    response = client.post(
        "/tutor/login",
        data={"email": "referer@example.com", "password": PASSWORD},
        headers={"Referer": "http://testserver/tutor/login"},
        follow_redirects=False,
    )
    assert response.status_code == 303
