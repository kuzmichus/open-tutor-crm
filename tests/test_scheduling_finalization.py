"""Финализация «Составления расписания» (TOCRM-85): пустой черновик.

Проверяется HTTP-путь, как у пользователя: страница карточки, партиал
панели, быстрая кнопка удаления и защита от устаревшей вкладки. Прямых
вызовов сервиса нет — только маршруты и разметка.
"""

import pytest

from app.database import SessionLocal
from app.scheduling.models.schedule_draft import ScheduleDraft
from app.scheduling.models.schedule_draft_member import ScheduleDraftMember
from app.scheduling.services.presentation import STALE_DELETE_MESSAGE

PASSWORD = "Секретный-Пароль-1"

# Текст блока пустого черновика и подпись кнопки.
EMPTY_TEXT = "В черновике нет учеников. Добавьте ученика или удалите черновик."
EMPTY_BUTTON = "Удалить пустой черновик"


@pytest.fixture()
def owner(client, tutor_factory):
    """Репетитор, вошедший в клиент; возвращает его id."""
    tutor_id = tutor_factory(email="schedules-final@example.com", password=PASSWORD)
    client.post(
        "/tutor/login",
        data={"email": "schedules-final@example.com", "password": PASSWORD},
        follow_redirects=False,
    )
    return tutor_id


def _create_draft(client, name="Финальный черновик", **overrides):
    """Создаёт черновик формой; возвращает ответ."""
    data = {
        "name": name,
        "min_members": "2",
        "max_members": "4",
        "duration_min": "60",
        "lessons_per_week": "2",
    }
    data.update(overrides)
    return client.post("/tutor/schedules", data=data, headers={"HX-Request": "true"})


def _draft_id_by_name(name: str) -> str:
    with SessionLocal() as db:
        return db.query(ScheduleDraft).filter_by(name=name).one().id


def _add_member(client, draft_id: str, student_id: str):
    """Добавляет ученика мгновенным htmx-действием панели."""
    return client.post(
        f"/tutor/schedules/{draft_id}/members",
        data={"student_id": student_id},
        headers={"HX-Request": "true"},
    )


# --------------------------------------------------------------------------
# Показ блока
# --------------------------------------------------------------------------


def test_empty_draft_shows_delete_block(owner, client):
    """Пустой черновик показывает блок и кнопку быстрого удаления."""
    _create_draft(client, name="Пустой финальный")
    draft_id = _draft_id_by_name("Пустой финальный")

    page = client.get(f"/tutor/schedules/{draft_id}")
    assert page.status_code == 200
    assert 'class="schedule-empty-draft"' in page.text
    assert EMPTY_TEXT in page.text
    assert EMPTY_BUTTON in page.text
    assert f'action="/tutor/schedules/{draft_id}/delete"' in page.text
    assert 'name="expect_empty"' in page.text
    assert "btn--destructive" in page.text
    assert 'data-lucide="trash-2"' in page.text
    # Счётчик состава в шапке панели остаётся.
    assert "0 учеников (мин. 2, макс. 4)" in page.text
    # Это статичное содержимое страницы, а не уведомление об action.
    start = page.text.index('class="schedule-empty-draft"')
    block = page.text[start : page.text.index("</div>", start)]
    assert "role=" not in block
    # Без htmx-атрибутов: на карточке нет сетки для подмены.
    assert "hx-post" not in block


def test_empty_draft_block_on_repeat_visit_without_run(owner, client):
    """Блок виден на каждом заходе пустого черновика, а не только после run."""
    _create_draft(client, name="Повторный заход")
    draft_id = _draft_id_by_name("Повторный заход")

    for url in (
        f"/tutor/schedules/{draft_id}",
        f"/tutor/schedules/{draft_id}?run=1",
        f"/tutor/schedules/{draft_id}",
    ):
        page = client.get(url)
        assert page.status_code == 200
        assert EMPTY_TEXT in page.text


def test_draft_with_member_hides_block(owner, client, student_factory):
    """Черновик с учеником блока не показывает."""
    _create_draft(client, name="С учеником")
    draft_id = _draft_id_by_name("С учеником")
    student_id = student_factory(tutor_id=owner, first_name="Занятый")

    _add_member(client, draft_id, student_id)

    page = client.get(f"/tutor/schedules/{draft_id}")
    assert EMPTY_TEXT not in page.text
    assert EMPTY_BUTTON not in page.text
    assert "Занятый" in page.text


def test_block_appears_after_removing_last_member(owner, client, student_factory):
    """Удаление последнего ученика возвращает блок без перезагрузки."""
    _create_draft(client, name="Опустевший состав")
    draft_id = _draft_id_by_name("Опустевший состав")
    student_id = student_factory(tutor_id=owner, first_name="Уходящий")
    _add_member(client, draft_id, student_id)
    with SessionLocal() as db:
        member_id = (
            db.query(ScheduleDraftMember).filter_by(draft_id=draft_id).one().id
        )

    removed = client.post(
        f"/tutor/schedules/{draft_id}/members/{member_id}/delete",
        headers={"HX-Request": "true"},
    )
    assert removed.status_code == 200
    assert EMPTY_TEXT in removed.text
    assert EMPTY_BUTTON in removed.text


def test_block_coexists_with_member_form_error(owner, client):
    """Блок показывается вместе с ошибкой формы панели."""
    _create_draft(client, name="Ошибка панели")
    draft_id = _draft_id_by_name("Ошибка панели")

    response = client.post(
        f"/tutor/schedules/{draft_id}/members",
        data={"student_id": ""},
        headers={"HX-Request": "true"},
    )
    assert response.status_code == 200
    assert "Выберите ученика." in response.text
    assert EMPTY_TEXT in response.text


def test_done_and_empty_block_shown_together(owner, client):
    """После распределения видны оба сообщения: окон и блок панели."""
    _create_draft(client, name="Всё распределено")
    draft_id = _draft_id_by_name("Всё распределено")

    page = client.get(f"/tutor/schedules/{draft_id}?run=1&done=1")
    assert page.status_code == 200
    assert "Все ученики распределены по группам" in page.text
    assert EMPTY_TEXT in page.text


# --------------------------------------------------------------------------
# Быстрое удаление
# --------------------------------------------------------------------------


def test_quick_delete_removes_empty_draft(owner, client):
    """POST с expect_empty=1 удаляет пустой черновик и ведёт на список."""
    _create_draft(client, name="Удаляемый пустой")
    draft_id = _draft_id_by_name("Удаляемый пустой")

    response = client.post(
        f"/tutor/schedules/{draft_id}/delete",
        data={"expect_empty": "1"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/tutor/schedules"

    with SessionLocal() as db:
        assert db.get(ScheduleDraft, draft_id) is None


def test_quick_delete_refuses_when_members_added(
    owner, client, student_factory
):
    """Устаревшая вкладка: состав пополнили — удаление отменено."""
    _create_draft(client, name="Не удалять с составом")
    draft_id = _draft_id_by_name("Не удалять с составом")
    student_id = student_factory(tutor_id=owner, first_name="Новый состав")
    _add_member(client, draft_id, student_id)

    response = client.post(
        f"/tutor/schedules/{draft_id}/delete",
        data={"expect_empty": "1"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"] == (
        f"/tutor/schedules/{draft_id}?stale_delete=1"
    )

    with SessionLocal() as db:
        assert db.get(ScheduleDraft, draft_id) is not None
        assert db.query(ScheduleDraftMember).filter_by(draft_id=draft_id).count() == 1

    page = client.get(response.headers["location"])
    assert page.status_code == 200
    assert STALE_DELETE_MESSAGE in page.text
    assert "Новый состав" in page.text


@pytest.mark.parametrize("htmx", [False, True])
def test_stale_guard_wins_over_htmx(owner, client, student_factory, htmx):
    """Guard срабатывает до ветки htmx и не шлёт событие удаления."""
    _create_draft(client, name="Guard до htmx")
    draft_id = _draft_id_by_name("Guard до htmx")
    student_id = student_factory(tutor_id=owner, first_name="Состав guard")
    _add_member(client, draft_id, student_id)

    headers = {"HX-Request": "true"} if htmx else {}
    response = client.post(
        f"/tutor/schedules/{draft_id}/delete",
        data={"expect_empty": "1"},
        headers=headers,
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"] == (
        f"/tutor/schedules/{draft_id}?stale_delete=1"
    )
    # События удаления нет: удаления не было.
    assert "schedule-deleted" not in response.headers.get("HX-Trigger", "")

    with SessionLocal() as db:
        assert db.get(ScheduleDraft, draft_id) is not None


def test_stale_message_repeats_on_refresh(owner, client, student_factory):
    """Флаг в адресе: обновление страницы повторяет сообщение."""
    _create_draft(client, name="Повтор сообщения")
    draft_id = _draft_id_by_name("Повтор сообщения")
    student_id = student_factory(tutor_id=owner, first_name="Состав повтора")
    _add_member(client, draft_id, student_id)

    url = f"/tutor/schedules/{draft_id}?stale_delete=1"
    for _ in range(2):
        page = client.get(url)
        assert STALE_DELETE_MESSAGE in page.text


def test_stale_message_absent_without_flag(owner, client):
    """Без флага сообщение об отмене удаления не показывается."""
    _create_draft(client, name="Без флага")
    draft_id = _draft_id_by_name("Без флага")

    page = client.get(f"/tutor/schedules/{draft_id}")
    assert STALE_DELETE_MESSAGE not in page.text


def test_usual_delete_of_non_empty_draft_still_works(
    owner, client, student_factory
):
    """Удаление без expect_empty (сетка и шапка) работает как прежде."""
    _create_draft(client, name="Обычное удаление")
    draft_id = _draft_id_by_name("Обычное удаление")
    student_id = student_factory(tutor_id=owner)
    _add_member(client, draft_id, student_id)

    # Без JS — 303 на список, черновик удалён вместе с составом.
    response = client.post(
        f"/tutor/schedules/{draft_id}/delete", follow_redirects=False
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/tutor/schedules"
    with SessionLocal() as db:
        assert db.get(ScheduleDraft, draft_id) is None
        assert db.query(ScheduleDraftMember).filter_by(draft_id=draft_id).count() == 0


def test_htmx_delete_returns_fresh_grid(owner, client):
    """Успешная htmx-ветка: свежая сетка и событие schedule-deleted."""
    _create_draft(client, name="Сетка после удаления")
    draft_id = _draft_id_by_name("Сетка после удаления")

    response = client.post(
        f"/tutor/schedules/{draft_id}/delete",
        data={"expect_empty": "1"},
        headers={"HX-Request": "true"},
    )
    assert response.status_code == 200
    assert response.headers["HX-Trigger"] == "schedule-deleted"
    assert "Сетка после удаления" not in response.text


# --------------------------------------------------------------------------
# Изоляция по репетитору
# --------------------------------------------------------------------------


def test_foreign_draft_quick_delete_is_404(owner, client, tutor_factory):
    """Чужой пустой черновик: удаление и карточка отвечают 404."""
    other_tutor = tutor_factory(email="schedules-foreign@example.com")
    with SessionLocal() as db:
        foreign = ScheduleDraft(
            tutor_id=other_tutor,
            name="Чужой пустой",
            min_members=2,
            max_members=4,
            duration_min=60,
            lessons_per_week=2,
        )
        db.add(foreign)
        db.commit()
        foreign_id = foreign.id

    page = client.get(f"/tutor/schedules/{foreign_id}")
    assert page.status_code == 404

    response = client.post(
        f"/tutor/schedules/{foreign_id}/delete",
        data={"expect_empty": "1"},
        follow_redirects=False,
    )
    assert response.status_code == 404

    with SessionLocal() as db:
        assert db.get(ScheduleDraft, foreign_id) is not None