"""CRUD черновиков расписания через HTTP: тот же путь, что у пользователя."""

import pytest

from app.database import SessionLocal
from app.scheduling.models.schedule_draft import ScheduleDraft
from app.scheduling.models.schedule_draft_interval import ScheduleDraftInterval
from app.scheduling.models.schedule_draft_member import ScheduleDraftMember

import re

PASSWORD = "Секретный-Пароль-1"


def _without_picker_options(html: str) -> str:
    """HTML без data-options пикера.

    JSON вариантов содержит имена ВСЕХ своих учеников (не только
    добавленных), поэтому «имени нет в тексте» проверяется после
    вырезания атрибута: иначе удалённый из черновика ученик «находился»
    бы в списке через варианты пикера.
    """
    return re.sub(r'data-options="[^"]*"', "", html)


@pytest.fixture()
def owner(client, tutor_factory):
    """Репетитор, вошедший в клиент; возвращает его id."""
    tutor_id = tutor_factory(email="schedules-crud@example.com", password=PASSWORD)
    client.post(
        "/tutor/login",
        data={"email": "schedules-crud@example.com", "password": PASSWORD},
        follow_redirects=False,
    )
    return tutor_id


def _create_draft(client, name="Черновик", **overrides):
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


def _member_id(draft_id: str) -> str:
    """Id единственного участника черновика."""
    with SessionLocal() as db:
        return (
            db.query(ScheduleDraftMember).filter_by(draft_id=draft_id).one().id
        )


def _interval_url(draft_id: str, member_id: str = "", suffix: str = "") -> str:
    """Маршрут интервалов участника черновика."""
    return f"/tutor/schedules/{draft_id}/members/{member_id}/intervals{suffix}"


# --------------------------------------------------------------------------
# Создание
# --------------------------------------------------------------------------


def test_create_draft_persists_all_fields(owner, client):
    response = _create_draft(client, name="Полный черновик")
    assert response.status_code == 200
    assert response.headers["HX-Trigger"] == "schedule-saved"

    with SessionLocal() as db:
        draft = db.query(ScheduleDraft).filter_by(name="Полный черновик").one()
        assert draft.tutor_id == owner
        assert draft.min_members == 2
        assert draft.max_members == 4
        assert draft.duration_min == 60
        assert draft.lessons_per_week == 2


def test_create_draft_without_htmx_redirects(owner, client):
    """Форма без JS работает: 303 на список вместо пустого ответа."""
    response = client.post(
        "/tutor/schedules",
        data={
            "name": "Без JS",
            "min_members": "2",
            "max_members": "4",
            "duration_min": "60",
            "lessons_per_week": "2",
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/tutor/schedules"
    with SessionLocal() as db:
        assert db.query(ScheduleDraft).filter_by(name="Без JS").count() == 1


def test_create_draft_empty_name_shows_error(owner, client):
    response = _create_draft(client, name="   ")
    assert response.status_code == 200
    assert "Укажите название черновика." in response.text
    assert "Новый черновик" in response.text  # модалка отрисована повторно
    with SessionLocal() as db:
        assert db.query(ScheduleDraft).count() == 0


def test_create_draft_min_above_max_shows_error(owner, client):
    response = _create_draft(client, name="Перевёрнутый", min_members="5", max_members="2")
    assert "Минимальный состав не может быть больше максимального." in response.text
    with SessionLocal() as db:
        assert db.query(ScheduleDraft).count() == 0


def test_create_draft_bad_duration_shows_error(owner, client):
    response = _create_draft(client, name="Странная длительность", duration_min="61")
    assert "Длительность занятия — из списка допустимых значений." in response.text
    with SessionLocal() as db:
        assert db.query(ScheduleDraft).count() == 0


def test_create_draft_garbage_number_shows_one_error(owner, client):
    """Мусор вместо числа — одно сообщение о поле, без дублей."""
    response = _create_draft(client, name="Мусорный состав", min_members="abc")
    assert "Минимальный состав — целое число." in response.text
    assert "Укажите минимальный состав группы." not in response.text
    with SessionLocal() as db:
        assert db.query(ScheduleDraft).count() == 0


# --------------------------------------------------------------------------
# Редактирование
# --------------------------------------------------------------------------


def test_edit_modal_fills_current_values(owner, client):
    _create_draft(client, name="Редактируемый")
    draft_id = _draft_id_by_name("Редактируемый")

    # htmx-запрос получает фрагмент модалки с AJAX-отправкой.
    modal = client.get(f"/tutor/schedules/{draft_id}/edit", headers={"HX-Request": "true"})
    assert modal.status_code == 200
    assert "Параметры черновика" in modal.text
    assert 'value="Редактируемый"' in modal.text
    assert f'hx-post="/tutor/schedules/{draft_id}"' in modal.text

    # Запрос без JS — полноценная страница формы с обычным POST.
    page = client.get(f"/tutor/schedules/{draft_id}/edit")
    assert page.status_code == 200
    assert 'value="Редактируемый"' in page.text
    assert f'action="/tutor/schedules/{draft_id}"' in page.text


def test_update_draft_changes_fields(owner, client):
    _create_draft(client, name="До правки")
    draft_id = _draft_id_by_name("До правки")

    response = client.post(
        f"/tutor/schedules/{draft_id}",
        data={
            "name": "После правки",
            "min_members": "3",
            "max_members": "6",
            "duration_min": "45",
            "lessons_per_week": "3",
        },
        headers={"HX-Request": "true"},
    )
    assert response.status_code == 200
    assert response.headers["HX-Trigger"] == "schedule-saved"

    with SessionLocal() as db:
        draft = db.get(ScheduleDraft, draft_id)
        assert draft.name == "После правки"
        assert (draft.min_members, draft.max_members) == (3, 6)
        assert draft.duration_min == 45
        assert draft.lessons_per_week == 3


def test_update_draft_with_error_keeps_old_values(owner, client):
    _create_draft(client, name="Ошибка правки")
    draft_id = _draft_id_by_name("Ошибка правки")

    response = client.post(
        f"/tutor/schedules/{draft_id}",
        data={
            "name": "",
            "min_members": "2",
            "max_members": "4",
            "duration_min": "60",
            "lessons_per_week": "2",
        },
        headers={"HX-Request": "true"},
    )
    assert "Укажите название черновика." in response.text
    with SessionLocal() as db:
        assert db.get(ScheduleDraft, draft_id).name == "Ошибка правки"


# --------------------------------------------------------------------------
# Удаление
# --------------------------------------------------------------------------


def test_delete_draft_removes_everything(owner, client, student_factory):
    student_id = student_factory(tutor_id=owner)
    _create_draft(client, name="Удаляемый")
    draft_id = _draft_id_by_name("Удаляемый")
    member_id = None

    client.post(
        f"/tutor/schedules/{draft_id}/members",
        data={"student_id": student_id},
        headers={"HX-Request": "true"},
    )
    member_id = _member_id(draft_id)
    client.post(
        _interval_url(draft_id, member_id),
        data={"weekday": "3", "start": "10:00", "end": "11:30"},
        headers={"HX-Request": "true"},
    )

    response = client.post(
        f"/tutor/schedules/{draft_id}/delete", headers={"HX-Request": "true"}
    )
    assert response.status_code == 200
    assert response.headers["HX-Trigger"] == "schedule-deleted"
    # Ответ — свежая сетка без удалённого черновика.
    assert "Удаляемый" not in response.text

    with SessionLocal() as db:
        assert db.get(ScheduleDraft, draft_id) is None
        assert db.query(ScheduleDraftMember).count() == 0
        assert db.query(ScheduleDraftInterval).count() == 0
    # Ученик остался.
    from app.student.models.student import Student

    with SessionLocal() as db:
        assert db.get(Student, student_id) is not None


def test_delete_draft_without_htmx_redirects(owner, client):
    _create_draft(client, name="Удаляемый без JS")
    draft_id = _draft_id_by_name("Удаляемый без JS")

    response = client.post(
        f"/tutor/schedules/{draft_id}/delete", follow_redirects=False
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/tutor/schedules"


# --------------------------------------------------------------------------
# Состав: добавление и удаление ученика
# --------------------------------------------------------------------------


def test_add_member_and_duplicate_error(owner, client, student_factory):
    student_id = student_factory(tutor_id=owner, first_name="Дублируемый")
    _create_draft(client, name="Состав с дублем")
    draft_id = _draft_id_by_name("Состав с дублем")

    first = client.post(
        f"/tutor/schedules/{draft_id}/members",
        data={"student_id": student_id},
        headers={"HX-Request": "true"},
    )
    assert first.status_code == 200
    assert "Дублируемый" in first.text
    assert "Ученик уже в черновике." not in first.text

    second = client.post(
        f"/tutor/schedules/{draft_id}/members",
        data={"student_id": student_id},
        headers={"HX-Request": "true"},
    )
    assert second.status_code == 200
    assert "Ученик уже в черновике." in second.text

    with SessionLocal() as db:
        assert db.query(ScheduleDraftMember).count() == 1


def test_add_member_without_htmx_redirects(owner, client, student_factory):
    student_id = student_factory(tutor_id=owner)
    _create_draft(client, name="Состав без JS")
    draft_id = _draft_id_by_name("Состав без JS")

    response = client.post(
        f"/tutor/schedules/{draft_id}/members",
        data={"student_id": student_id},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"] == f"/tutor/schedules/{draft_id}"
    with SessionLocal() as db:
        assert db.query(ScheduleDraftMember).count() == 1


def test_add_member_without_choice_shows_error(owner, client):
    _create_draft(client, name="Пустой выбор")
    draft_id = _draft_id_by_name("Пустой выбор")

    response = client.post(
        f"/tutor/schedules/{draft_id}/members",
        data={"student_id": ""},
        headers={"HX-Request": "true"},
    )
    assert "Выберите ученика." in response.text


def test_excluded_student_not_offered_by_picker(owner, client, student_factory):
    """Добавленный ученик исчезает из вариантов пикера."""
    added = student_factory(tutor_id=owner, first_name="Добавленный")
    waiting = student_factory(tutor_id=owner, first_name="Ожидающий")
    _create_draft(client, name="Пикер без добавленных")
    draft_id = _draft_id_by_name("Пикер без добавленных")

    client.post(
        f"/tutor/schedules/{draft_id}/members",
        data={"student_id": added},
        headers={"HX-Request": "true"},
    )
    partial = client.get(f"/tutor/schedules/{draft_id}/members")
    assert "Ожидающий" in partial.text  # вариант ещё в data-options
    # Добавленный ученик в data-options не попадает.
    import re

    match = re.search(r'data-options="([^"]*)"', partial.text)
    assert match is not None
    assert added not in match.group(1)


def test_remove_member_keeps_student(owner, client, student_factory):
    student_id = student_factory(tutor_id=owner, first_name="Убираемый")
    _create_draft(client, name="Уборка участника")
    draft_id = _draft_id_by_name("Уборка участника")

    client.post(
        f"/tutor/schedules/{draft_id}/members",
        data={"student_id": student_id},
        headers={"HX-Request": "true"},
    )
    with SessionLocal() as db:
        member_id = (
            db.query(ScheduleDraftMember).filter_by(draft_id=draft_id).one().id
        )

    response = client.post(
        f"/tutor/schedules/{draft_id}/members/{member_id}/delete",
        headers={"HX-Request": "true"},
    )
    assert response.status_code == 200
    assert "Убираемый" not in _without_picker_options(response.text)
    with SessionLocal() as db:
        assert db.query(ScheduleDraftMember).count() == 0
    from app.student.models.student import Student

    with SessionLocal() as db:
        assert db.get(Student, student_id) is not None


def test_archived_student_not_offered(owner, client, student_factory):
    """Архивный ученик не предлагается в пикере (правило new/active)."""
    student_factory(tutor_id=owner, first_name="Архивный", status="archived")
    student_factory(tutor_id=owner, first_name="Активный", status="active")
    _create_draft(client, name="Только активные")
    draft_id = _draft_id_by_name("Только активные")

    partial = client.get(f"/tutor/schedules/{draft_id}/members")
    import re

    match = re.search(r'data-options="([^"]*)"', partial.text)
    assert match is not None
    options = match.group(1)
    assert "Активный" in options
    assert "Архивный" not in options


# --------------------------------------------------------------------------
# Интервалы: добавление и удаление
# --------------------------------------------------------------------------


def test_add_interval_and_exact_duplicate_error(owner, client, student_factory):
    student_id = student_factory(tutor_id=owner)
    _create_draft(client, name="Интервалы с дублем")
    draft_id = _draft_id_by_name("Интервалы с дублем")
    client.post(
        f"/tutor/schedules/{draft_id}/members",
        data={"student_id": student_id},
        headers={"HX-Request": "true"},
    )
    member_id = _member_id(draft_id)
    payload = {"weekday": "1", "start": "16:00", "end": "18:00"}

    first = client.post(
        _interval_url(draft_id, member_id),
        data=payload,
        headers={"HX-Request": "true"},
    )
    assert first.status_code == 200
    assert "Вт, 16:00–18:00" in first.text

    # Пересечение с другим временем — разрешено.
    overlap = client.post(
        _interval_url(draft_id, member_id),
        data={"weekday": "1", "start": "17:00", "end": "19:00"},
        headers={"HX-Request": "true"},
    )
    assert overlap.status_code == 200
    assert "Такой интервал уже есть" not in overlap.text
    assert "Вт, 17:00–19:00" in overlap.text

    # Точный дубль у того же ученика — ошибка формы.
    second = client.post(
        _interval_url(draft_id, member_id),
        data=payload,
        headers={"HX-Request": "true"},
    )
    assert "Такой интервал уже есть у этого ученика." in second.text

    with SessionLocal() as db:
        assert (
            db.query(ScheduleDraftInterval)
            .filter_by(member_id=member_id)
            .count()
            == 2
        )


def test_same_interval_for_different_members_allowed(owner, client, student_factory):
    """Точный дубль разрешён у разных участников: доступность у каждого своя."""
    first_student = student_factory(tutor_id=owner, first_name="Первый")
    second_student = student_factory(tutor_id=owner, first_name="Второй")
    _create_draft(client, name="Дубль между учениками")
    draft_id = _draft_id_by_name("Дубль между учениками")
    payload = {"weekday": "1", "start": "16:00", "end": "18:00"}

    client.post(
        f"/tutor/schedules/{draft_id}/members",
        data={"student_id": first_student},
        headers={"HX-Request": "true"},
    )
    client.post(
        f"/tutor/schedules/{draft_id}/members",
        data={"student_id": second_student},
        headers={"HX-Request": "true"},
    )
    with SessionLocal() as db:
        members = (
            db.query(ScheduleDraftMember)
            .filter_by(draft_id=draft_id)
            .order_by(ScheduleDraftMember.created_at)
            .all()
        )
        first_member, second_member = members[0].id, members[1].id

    first = client.post(
        _interval_url(draft_id, first_member),
        data=payload,
        headers={"HX-Request": "true"},
    )
    second = client.post(
        _interval_url(draft_id, second_member),
        data=payload,
        headers={"HX-Request": "true"},
    )
    assert "Такой интервал уже есть" not in first.text
    assert "Такой интервал уже есть" not in second.text
    with SessionLocal() as db:
        assert db.query(ScheduleDraftInterval).count() == 2


def test_add_interval_end_before_start_shows_error(owner, client, student_factory):
    student_id = student_factory(tutor_id=owner)
    _create_draft(client, name="Перевёрнутый интервал")
    draft_id = _draft_id_by_name("Перевёрнутый интервал")
    client.post(
        f"/tutor/schedules/{draft_id}/members",
        data={"student_id": student_id},
        headers={"HX-Request": "true"},
    )
    member_id = _member_id(draft_id)

    response = client.post(
        _interval_url(draft_id, member_id),
        data={"weekday": "1", "start": "18:00", "end": "16:00"},
        headers={"HX-Request": "true"},
    )
    assert "Время окончания должно быть позже времени начала." in response.text
    with SessionLocal() as db:
        assert db.query(ScheduleDraftInterval).count() == 0


def test_add_interval_missing_fields_shows_errors(owner, client, student_factory):
    student_id = student_factory(tutor_id=owner)
    _create_draft(client, name="Неполный интервал")
    draft_id = _draft_id_by_name("Неполный интервал")
    client.post(
        f"/tutor/schedules/{draft_id}/members",
        data={"student_id": student_id},
        headers={"HX-Request": "true"},
    )
    member_id = _member_id(draft_id)

    response = client.post(
        _interval_url(draft_id, member_id),
        data={"weekday": "", "start": "", "end": ""},
        headers={"HX-Request": "true"},
    )
    assert "Выберите день недели." in response.text
    assert "Укажите время начала." in response.text
    assert "Укажите время окончания." in response.text


def test_add_interval_error_keeps_entered_values(owner, client, student_factory):
    student_id = student_factory(tutor_id=owner)
    _create_draft(client, name="Форма интервала с ошибкой")
    draft_id = _draft_id_by_name("Форма интервала с ошибкой")
    client.post(
        f"/tutor/schedules/{draft_id}/members",
        data={"student_id": student_id},
        headers={"HX-Request": "true"},
    )
    member_id = _member_id(draft_id)

    response = client.post(
        _interval_url(draft_id, member_id),
        data={"weekday": "4", "start": "09:00", "end": "08:00"},
        headers={"HX-Request": "true"},
    )
    # Введённые значения не теряются при повторной отрисовке.
    assert 'value="09:00"' in response.text
    assert 'value="08:00"' in response.text
    # Выбранный день (Пт, value=4) помечен selected.
    selected_option = re.search(
        r'<option value="4"\s+selected>', response.text
    )
    assert selected_option is not None


def test_intervals_sorted_by_day_then_time(owner, client, student_factory):
    student_id = student_factory(tutor_id=owner)
    _create_draft(client, name="Сортировка интервалов")
    draft_id = _draft_id_by_name("Сортировка интервалов")
    client.post(
        f"/tutor/schedules/{draft_id}/members",
        data={"student_id": student_id},
        headers={"HX-Request": "true"},
    )
    member_id = _member_id(draft_id)

    client.post(
        _interval_url(draft_id, member_id),
        data={"weekday": "3", "start": "10:00", "end": "11:00"},
        headers={"HX-Request": "true"},
    )
    client.post(
        _interval_url(draft_id, member_id),
        data={"weekday": "1", "start": "18:00", "end": "19:00"},
        headers={"HX-Request": "true"},
    )
    client.post(
        _interval_url(draft_id, member_id),
        data={"weekday": "1", "start": "09:00", "end": "10:00"},
        headers={"HX-Request": "true"},
    )

    partial = client.get(_interval_url(draft_id, member_id)).text
    first = partial.index("Вт, 09:00–10:00")
    second = partial.index("Вт, 18:00–19:00")
    third = partial.index("Чт, 10:00–11:00")
    assert first < second < third


def test_intervals_shown_under_member_row(owner, client, student_factory):
    """Интервалы ученика видны в панели состава под его строкой, а не общим списком."""
    student_id = student_factory(tutor_id=owner, first_name="Ваня")
    _create_draft(client, name="Интервалы у строки ученика")
    draft_id = _draft_id_by_name("Интервалы у строки ученика")
    client.post(
        f"/tutor/schedules/{draft_id}/members",
        data={"student_id": student_id},
        headers={"HX-Request": "true"},
    )
    member_id = _member_id(draft_id)
    client.post(
        _interval_url(draft_id, member_id),
        data={"weekday": "1", "start": "16:00", "end": "18:00"},
        headers={"HX-Request": "true"},
    )

    page = client.get(f"/tutor/schedules/{draft_id}").text
    assert "Интервалы: Ваня" in page
    assert "Вт, 16:00–18:00" in page
    assert f'id="member-intervals-{member_id}"' in page
    assert f'hx-target="#member-intervals-{member_id}"' in page
    # Общий список интервалов черновика больше не существует.
    assert "draft-intervals" not in page


def test_remove_interval(owner, client, student_factory):
    student_id = student_factory(tutor_id=owner)
    _create_draft(client, name="Удаление интервала")
    draft_id = _draft_id_by_name("Удаление интервала")
    client.post(
        f"/tutor/schedules/{draft_id}/members",
        data={"student_id": student_id},
        headers={"HX-Request": "true"},
    )
    member_id = _member_id(draft_id)
    client.post(
        _interval_url(draft_id, member_id),
        data={"weekday": "5", "start": "12:00", "end": "13:00"},
        headers={"HX-Request": "true"},
    )
    with SessionLocal() as db:
        interval_id = (
            db.query(ScheduleDraftInterval)
            .filter_by(member_id=member_id)
            .one()
            .id
        )

    response = client.post(
        _interval_url(draft_id, member_id, f"/{interval_id}/delete"),
        headers={"HX-Request": "true"},
    )
    assert response.status_code == 200
    assert "Пт, 12:00–13:00" not in response.text
    assert "Интервалов пока нет — добавьте день и время." in response.text
    with SessionLocal() as db:
        assert db.query(ScheduleDraftInterval).count() == 0


def test_add_interval_without_htmx_redirects(owner, client, student_factory):
    student_id = student_factory(tutor_id=owner)
    _create_draft(client, name="Интервал без JS")
    draft_id = _draft_id_by_name("Интервал без JS")
    client.post(
        f"/tutor/schedules/{draft_id}/members",
        data={"student_id": student_id},
        headers={"HX-Request": "true"},
    )
    member_id = _member_id(draft_id)

    response = client.post(
        _interval_url(draft_id, member_id),
        data={"weekday": "2", "start": "14:00", "end": "15:00"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"] == f"/tutor/schedules/{draft_id}"
    with SessionLocal() as db:
        assert db.query(ScheduleDraftInterval).count() == 1


def test_removing_member_deletes_his_intervals(owner, client, student_factory):
    """Убрали участника — его интервалы ушли, черновик и соседние строки целы."""
    first_student = student_factory(tutor_id=owner, first_name="Уходящий")
    second_student = student_factory(tutor_id=owner, first_name="Остающийся")
    _create_draft(client, name="Удаление участника с интервалами")
    draft_id = _draft_id_by_name("Удаление участника с интервалами")
    client.post(
        f"/tutor/schedules/{draft_id}/members",
        data={"student_id": first_student},
        headers={"HX-Request": "true"},
    )
    client.post(
        f"/tutor/schedules/{draft_id}/members",
        data={"student_id": second_student},
        headers={"HX-Request": "true"},
    )
    with SessionLocal() as db:
        members = (
            db.query(ScheduleDraftMember)
            .filter_by(draft_id=draft_id)
            .order_by(ScheduleDraftMember.created_at)
            .all()
        )
        first_member, second_member = members[0].id, members[1].id

    client.post(
        _interval_url(draft_id, first_member),
        data={"weekday": "0", "start": "10:00", "end": "11:00"},
        headers={"HX-Request": "true"},
    )
    client.post(
        _interval_url(draft_id, second_member),
        data={"weekday": "1", "start": "12:00", "end": "13:00"},
        headers={"HX-Request": "true"},
    )

    response = client.post(
        f"/tutor/schedules/{draft_id}/members/{first_member}/delete",
        headers={"HX-Request": "true"},
    )
    assert response.status_code == 200
    assert "Чт, 10:00–11:00" not in response.text
    assert "Вт, 12:00–13:00" in response.text
    with SessionLocal() as db:
        assert db.query(ScheduleDraftMember).count() == 1
        assert db.query(ScheduleDraftInterval).count() == 1


def test_update_draft_event_refreshes_panels(owner, client):
    """Событие schedule-saved перезапрашивает панель состава и секцию окон."""
    _create_draft(client, name="Обновляемый")
    draft_id = _draft_id_by_name("Обновляемый")

    page = client.get(f"/tutor/schedules/{draft_id}").text
    for panel_id in ("draft-members", "draft-windows"):
        start = page.index(f'id="{panel_id}"')
        chunk = page[start : start + 400]
        assert 'schedule-saved from:body' in chunk


def test_add_interval_success_triggers_schedule_changed(owner, client, student_factory):
    """Успешное добавление интервала шлёт `schedule-changed` для секции окон."""
    student_id = student_factory(tutor_id=owner)
    _create_draft(client, name="Событие добавления")
    draft_id = _draft_id_by_name("Событие добавления")
    client.post(
        f"/tutor/schedules/{draft_id}/members",
        data={"student_id": student_id},
        headers={"HX-Request": "true"},
    )
    member_id = _member_id(draft_id)

    response = client.post(
        _interval_url(draft_id, member_id),
        data={"weekday": "1", "start": "16:00", "end": "18:00"},
        headers={"HX-Request": "true"},
    )
    assert response.status_code == 200
    assert response.headers["HX-Trigger"] == "schedule-changed"
    assert "Вт, 16:00–18:00" in response.text


def test_add_interval_error_has_no_schedule_changed(owner, client, student_factory):
    """Ошибка добавления событие не шлёт: список интервалов не изменился."""
    student_id = student_factory(tutor_id=owner)
    _create_draft(client, name="Ошибка события")
    draft_id = _draft_id_by_name("Ошибка события")
    client.post(
        f"/tutor/schedules/{draft_id}/members",
        data={"student_id": student_id},
        headers={"HX-Request": "true"},
    )
    member_id = _member_id(draft_id)

    response = client.post(
        _interval_url(draft_id, member_id),
        data={"weekday": "1", "start": "18:00", "end": "16:00"},
        headers={"HX-Request": "true"},
    )
    assert "HX-Trigger" not in response.headers


def test_delete_interval_triggers_schedule_changed(owner, client, student_factory):
    """Успешное удаление интервала тоже шлёт `schedule-changed`."""
    student_id = student_factory(tutor_id=owner)
    _create_draft(client, name="Событие удаления")
    draft_id = _draft_id_by_name("Событие удаления")
    client.post(
        f"/tutor/schedules/{draft_id}/members",
        data={"student_id": student_id},
        headers={"HX-Request": "true"},
    )
    member_id = _member_id(draft_id)
    client.post(
        _interval_url(draft_id, member_id),
        data={"weekday": "2", "start": "14:00", "end": "15:00"},
        headers={"HX-Request": "true"},
    )
    with SessionLocal() as db:
        interval_id = (
            db.query(ScheduleDraftInterval)
            .filter_by(member_id=member_id)
            .one()
            .id
        )

    response = client.post(
        _interval_url(draft_id, member_id, f"/{interval_id}/delete"),
        headers={"HX-Request": "true"},
    )
    assert response.status_code == 200
    assert response.headers["HX-Trigger"] == "schedule-changed"


def test_member_change_resets_windows(owner, client, student_factory):
    """Изменение состава шлёт `schedule-changed`: доступность изменилась."""
    student_id = student_factory(tutor_id=owner)
    _create_draft(client, name="Сброс по составу")
    draft_id = _draft_id_by_name("Сброс по составу")

    response = client.post(
        f"/tutor/schedules/{draft_id}/members",
        data={"student_id": student_id},
        headers={"HX-Request": "true"},
    )
    assert response.headers["HX-Trigger"] == "schedule-changed"

    with SessionLocal() as db:
        member_id = (
            db.query(ScheduleDraftMember).filter_by(draft_id=draft_id).one().id
        )
    delete_response = client.post(
        f"/tutor/schedules/{draft_id}/members/{member_id}/delete",
        headers={"HX-Request": "true"},
    )
    assert delete_response.headers["HX-Trigger"] == "schedule-changed"


def test_member_add_error_has_no_schedule_changed(owner, client, student_factory):
    """Ошибка изменения состава событие не шлёт: состав не изменился."""
    student_id = student_factory(tutor_id=owner)
    _create_draft(client, name="Ошибка состава")
    draft_id = _draft_id_by_name("Ошибка состава")
    client.post(
        f"/tutor/schedules/{draft_id}/members",
        data={"student_id": student_id},
        headers={"HX-Request": "true"},
    )

    response = client.post(
        f"/tutor/schedules/{draft_id}/members",
        data={"student_id": student_id},
        headers={"HX-Request": "true"},
    )
    assert "Ученик уже в черновике." in response.text
    assert "HX-Trigger" not in response.headers
