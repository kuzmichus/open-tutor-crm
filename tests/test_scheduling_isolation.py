"""Изоляция данных модуля scheduling: чужой репетитор — 404, не 403.

Существование чужой записи не раскрывается: несуществующий черновик и
чужой неотличимы на всех маршрутах, включая мгновенные действия с
участниками и интервалами (строка принадлежит черновику через FK).
"""

import pytest

from app.database import SessionLocal
from app.scheduling.models.schedule_draft import ScheduleDraft
from app.scheduling.models.schedule_draft_interval import ScheduleDraftInterval
from app.scheduling.models.schedule_draft_member import ScheduleDraftMember

PASSWORD = "Секретный-Пароль-1"


@pytest.fixture()
def owner(client, tutor_factory):
    """Репетитор-владелец черновика (в клиенте не залогинен)."""
    return tutor_factory(email="schedules-isolation-owner@example.com")


@pytest.fixture()
def stranger(client, tutor_factory):
    """Чужой репетитор, вошедший в клиент; возвращает его id."""
    tutor_id = tutor_factory(
        email="schedules-isolation-other@example.com", password=PASSWORD
    )
    client.post(
        "/tutor/login",
        data={"email": "schedules-isolation-other@example.com", "password": PASSWORD},
        follow_redirects=False,
    )
    return tutor_id


@pytest.fixture()
def foreign_draft(owner, student_factory):
    """Черновик владельца с одним участником и одним интервалом."""
    student_id = student_factory(tutor_id=owner)
    with SessionLocal() as db:
        draft = ScheduleDraft(
            tutor_id=owner,
            name="Чужой черновик",
            min_members=2,
            max_members=4,
            duration_min=60,
            lessons_per_week=2,
        )
        db.add(draft)
        db.flush()
        member = ScheduleDraftMember(draft_id=draft.id, student_id=student_id)
        db.add(member)
        db.flush()
        db.add(
            ScheduleDraftInterval(
                member_id=member.id, weekday=1, start_min=960, end_min=1080
            )
        )
        db.commit()
        return draft.id


def _member_id(draft_id: str) -> str:
    """Id единственного участника черновика."""
    with SessionLocal() as db:
        return (
            db.query(ScheduleDraftMember).filter_by(draft_id=draft_id).one().id
        )


def test_foreign_draft_page_is_404(stranger, client, foreign_draft):
    assert client.get(f"/tutor/schedules/{foreign_draft}").status_code == 404


def test_missing_draft_page_is_404(stranger, client):
    assert client.get("/tutor/schedules/no-such-draft").status_code == 404


def test_foreign_draft_edit_modal_is_404(stranger, client, foreign_draft):
    assert client.get(f"/tutor/schedules/{foreign_draft}/edit").status_code == 404


def test_foreign_draft_update_is_404(stranger, client, foreign_draft):
    response = client.post(
        f"/tutor/schedules/{foreign_draft}",
        data={
            "name": "Перехваченный",
            "min_members": "2",
            "max_members": "4",
            "duration_min": "60",
            "lessons_per_week": "2",
        },
    )
    assert response.status_code == 404
    with SessionLocal() as db:
        assert db.get(ScheduleDraft, foreign_draft).name == "Чужой черновик"


def test_foreign_draft_delete_is_404(stranger, client, foreign_draft):
    assert (
        client.post(f"/tutor/schedules/{foreign_draft}/delete").status_code == 404
    )
    with SessionLocal() as db:
        assert db.get(ScheduleDraft, foreign_draft) is not None


def test_foreign_members_panel_is_404(stranger, client, foreign_draft):
    assert (
        client.get(f"/tutor/schedules/{foreign_draft}/members").status_code == 404
    )


def test_add_member_to_foreign_draft_is_404(stranger, client, foreign_draft, student_factory):
    """Чужой ученик не виден, поэтому и добавлять его некуда: 404."""
    own_student = student_factory(tutor_id=stranger)
    response = client.post(
        f"/tutor/schedules/{foreign_draft}/members",
        data={"student_id": own_student},
    )
    assert response.status_code == 404
    with SessionLocal() as db:
        assert db.query(ScheduleDraftMember).count() == 1  # только исходный


def test_foreign_member_delete_is_404(stranger, client, foreign_draft):
    member_id = _member_id(foreign_draft)
    assert (
        client.post(
            f"/tutor/schedules/{foreign_draft}/members/{member_id}/delete"
        ).status_code
        == 404
    )
    with SessionLocal() as db:
        assert db.get(ScheduleDraftMember, member_id) is not None


def test_foreign_intervals_panel_is_404(stranger, client, foreign_draft):
    member_id = _member_id(foreign_draft)
    assert (
        client.get(
            f"/tutor/schedules/{foreign_draft}/members/{member_id}/intervals"
        ).status_code
        == 404
    )


def test_add_interval_to_foreign_draft_is_404(stranger, client, foreign_draft):
    member_id = _member_id(foreign_draft)
    response = client.post(
        f"/tutor/schedules/{foreign_draft}/members/{member_id}/intervals",
        data={"weekday": "1", "start": "09:00", "end": "10:00"},
    )
    assert response.status_code == 404
    with SessionLocal() as db:
        assert (
            db.query(ScheduleDraftInterval)
            .filter_by(member_id=member_id)
            .count()
            == 1
        )


def test_foreign_interval_delete_is_404(stranger, client, foreign_draft):
    member_id = _member_id(foreign_draft)
    with SessionLocal() as db:
        interval_id = (
            db.query(ScheduleDraftInterval)
            .filter_by(member_id=member_id)
            .one()
            .id
        )
    assert (
        client.post(
            f"/tutor/schedules/{foreign_draft}/members/{member_id}"
            f"/intervals/{interval_id}/delete"
        ).status_code
        == 404
    )
    with SessionLocal() as db:
        assert db.get(ScheduleDraftInterval, interval_id) is not None


def test_foreign_grid_hides_draft(stranger, client, foreign_draft):
    """В сетке чужого репетитора чужой черновик не виден."""
    response = client.get("/tutor/schedules")
    assert response.status_code == 200
    assert "Чужой черновик" not in response.text


def test_foreign_draft_header_is_404(stranger, client, foreign_draft):
    """Партиал шапки чужого черновика — 404, как и сама страница."""
    assert (
        client.get(f"/tutor/schedules/{foreign_draft}/header").status_code == 404
    )


@pytest.mark.parametrize("query", ["", "?run=1"])
def test_foreign_draft_windows_are_404(stranger, client, foreign_draft, query):
    """Партиал окон чужого черновика — 404, с запуском и без."""
    assert (
        client.get(f"/tutor/schedules/{foreign_draft}/windows{query}").status_code
        == 404
    )


def test_foreign_draft_page_with_run_is_404(stranger, client, foreign_draft):
    """Страница чужого черновика с явным запуском подбора — 404."""
    assert (
        client.get(f"/tutor/schedules/{foreign_draft}?run=1").status_code == 404
    )


def test_missing_draft_windows_are_404(stranger, client):
    """Несуществующий черновик неотличим от чужого и на маршруте окон."""
    assert (
        client.get("/tutor/schedules/no-such-draft/windows").status_code == 404
    )
    assert (
        client.get("/tutor/schedules/no-such-draft?run=1").status_code == 404
    )


# --------------------------------------------------------------------------
# Цепочка доступа внутри своих черновиков: участник и интервал сверяются
# с URL, а не только с владельцем черновика.
# --------------------------------------------------------------------------


@pytest.fixture()
def own_client(client, tutor_factory):
    """Репетитор, вошедший в клиент, для проверок цепочки своих записей."""
    tutor_id = tutor_factory(
        email="schedules-isolation-self@example.com", password=PASSWORD
    )
    client.post(
        "/tutor/login",
        data={"email": "schedules-isolation-self@example.com", "password": PASSWORD},
        follow_redirects=False,
    )
    return tutor_id


def _draft_with_member(tutor_id: str, student_id: str, name: str) -> tuple[str, str]:
    """Черновик с одним участником; возвращает (draft_id, member_id)."""
    with SessionLocal() as db:
        draft = ScheduleDraft(
            tutor_id=tutor_id,
            name=name,
            min_members=2,
            max_members=4,
            duration_min=60,
            lessons_per_week=2,
        )
        db.add(draft)
        db.flush()
        member = ScheduleDraftMember(draft_id=draft.id, student_id=student_id)
        db.add(member)
        db.commit()
        return draft.id, member.id


def test_member_of_another_own_draft_is_404(own_client, client, student_factory):
    """Участник другого собственного черновика в URL даёт 404."""
    student_id = student_factory(tutor_id=own_client)
    first_draft, _ = _draft_with_member(own_client, student_id, "Первый")
    _, second_member = _draft_with_member(own_client, student_id, "Второй")

    assert (
        client.get(
            f"/tutor/schedules/{first_draft}/members/{second_member}/intervals"
        ).status_code
        == 404
    )
    response = client.post(
        f"/tutor/schedules/{first_draft}/members/{second_member}/intervals",
        data={"weekday": "1", "start": "09:00", "end": "10:00"},
    )
    assert response.status_code == 404


def test_interval_of_another_member_is_404(own_client, client, student_factory):
    """Интервал соседнего участника того же черновика через чужой member_id — 404."""
    first_student = student_factory(tutor_id=own_client)
    second_student = student_factory(tutor_id=own_client)
    with SessionLocal() as db:
        draft = ScheduleDraft(
            tutor_id=own_client,
            name="Два участника",
            min_members=2,
            max_members=4,
            duration_min=60,
            lessons_per_week=2,
        )
        db.add(draft)
        db.flush()
        first = ScheduleDraftMember(draft_id=draft.id, student_id=first_student)
        second = ScheduleDraftMember(draft_id=draft.id, student_id=second_student)
        db.add_all([first, second])
        db.flush()
        interval = ScheduleDraftInterval(
            member_id=first.id, weekday=1, start_min=600, end_min=700
        )
        db.add(interval)
        db.commit()
        draft_id, first_id, second_id, interval_id = (
            draft.id,
            first.id,
            second.id,
            interval.id,
        )

    # Интервал существует, но указан member_id соседа — 404 без изменений.
    response = client.post(
        f"/tutor/schedules/{draft_id}/members/{second_id}"
        f"/intervals/{interval_id}/delete"
    )
    assert response.status_code == 404
    with SessionLocal() as db:
        assert db.get(ScheduleDraftInterval, interval_id) is not None


def test_old_interval_routes_are_gone(own_client, client, student_factory):
    """Старые маршруты интервалов черновика удалены без редиректов."""
    student_id = student_factory(tutor_id=own_client)
    draft_id, member_id = _draft_with_member(own_client, student_id, "Старые URL")

    assert client.get(f"/tutor/schedules/{draft_id}/intervals").status_code == 404
    response = client.post(
        f"/tutor/schedules/{draft_id}/intervals",
        data={"weekday": "1", "start": "09:00", "end": "10:00"},
    )
    assert response.status_code == 404
    with SessionLocal() as db:
        assert db.query(ScheduleDraftInterval).count() == 0

    # Новый маршрут работает — старый именно отсутствует, а не сломан.
    assert (
        client.get(
            f"/tutor/schedules/{draft_id}/members/{member_id}/intervals"
        ).status_code
        == 200
    )
