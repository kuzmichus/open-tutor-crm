"""Создание группы и серии из предложенного окна черновика (TOCRM-83).

Проверяется тот же путь, что у пользователя: черновик с составом и
интервалами → секция «Предложенные окна» → POST «Создать занятия» →
303 на полноценную страницу формы урока → POST штатных полей серии.
Проверяются автоимя и состав группы, предзаполнение, очистка состава
только после полной недельной серии и изоляция по репетитору.
"""

import calendar
import json
import re
from datetime import date, datetime, timedelta

import pytest

from app.database import SessionLocal
from app.group.models.group import Group
from app.group.models.group_member import GroupMember
from app.lesson.models.lesson import Lesson
from app.lesson.models.lesson_series import LessonSeries
from app.scheduling.models.schedule_draft import ScheduleDraft
from app.scheduling.models.schedule_draft_interval import ScheduleDraftInterval
from app.scheduling.models.schedule_draft_member import ScheduleDraftMember
from app.tutor.services.settings import save_settings

PASSWORD = "Секретный-Пароль-1"

WEEKDAY_LABELS = ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс")


@pytest.fixture()
def owner(client, tutor_factory):
    """Репетитор, вошедший в клиент; возвращает его id."""
    tutor_id = tutor_factory(email="window-lessons@example.com", password=PASSWORD)
    client.post(
        "/tutor/login",
        data={"email": "window-lessons@example.com", "password": PASSWORD},
        follow_redirects=False,
    )
    return tutor_id


@pytest.fixture()
def stranger(client, tutor_factory):
    """Чужой репетитор, вошедший в клиент."""
    tutor_id = tutor_factory(
        email="window-lessons-other@example.com", password=PASSWORD
    )
    client.post(
        "/tutor/login",
        data={"email": "window-lessons-other@example.com", "password": PASSWORD},
        follow_redirects=False,
    )
    return tutor_id


def _draft(
    owner,
    student_ids,
    *,
    name="Осенний черновик",
    duration_min=60,
    lessons_per_week=1,
    intervals=((0, 1080, 1140),),
):
    """Черновик с составом и интервалами напрямую в БД.

    Возвращает id черновика. Интервалы по умолчанию — «Пн, 18:00–19:00»:
    движок подбора на свежем репетиторе даёт ровно это окно.
    """
    with SessionLocal() as db:
        draft = ScheduleDraft(
            tutor_id=owner,
            name=name,
            min_members=1,
            max_members=4,
            duration_min=duration_min,
            lessons_per_week=lessons_per_week,
        )
        db.add(draft)
        db.flush()
        for student_id in student_ids:
            member = ScheduleDraftMember(draft_id=draft.id, student_id=student_id)
            db.add(member)
            db.flush()
            for weekday, start_min, end_min in intervals:
                db.add(
                    ScheduleDraftInterval(
                        member_id=member.id,
                        weekday=weekday,
                        start_min=start_min,
                        end_min=end_min,
                    )
                )
        db.commit()
        return draft.id


def _counts(draft_id):
    """Число участников, интервалов, групп, уроков и серий."""
    with SessionLocal() as db:
        return {
            "members": db.query(ScheduleDraftMember)
            .filter_by(draft_id=draft_id)
            .count(),
            "intervals": db.query(ScheduleDraftInterval)
            .join(
                ScheduleDraftMember,
                ScheduleDraftMember.id == ScheduleDraftInterval.member_id,
            )
            .filter(ScheduleDraftMember.draft_id == draft_id)
            .count(),
            "groups": db.query(Group).count(),
            "group_members": db.query(GroupMember).count(),
            "lessons": db.query(Lesson).count(),
            "series": db.query(LessonSeries).count(),
        }


def _slots_from_page(page: str) -> list[tuple[int, int]]:
    """Слоты `weekday:start_min` из флажков каталога окон."""
    raw = re.findall(r'name="slot" value="(\d+):(\d+)"', page)
    assert raw, "кнопки создания нет"
    return [(int(weekday), int(start)) for weekday, start in raw]


def _starts_at_value(page: str) -> str:
    """Предзаполненное значение поля «Начало» (datetime-local)."""
    match = re.search(
        r'id="lesson-starts-at"[^>]*value="([^"]*)"', page
    )
    assert match is not None
    return match.group(1)


def _only_group_id() -> str:
    """id единственной группы в БД.

    Селект цели на странице рисует значение Alpine-биндингом (`:value`),
    поэтому id группы берём из БД, а не из разметки.
    """
    with SessionLocal() as db:
        groups = db.query(Group).all()
        assert len(groups) == 1
        return groups[0].id


def _create_lessons(client, draft_id, slots):
    """POST каталога: набор `slot` на всю волну."""
    return client.post(
        f"/tutor/schedules/{draft_id}/create-lessons",
        data={"slot": [f"{weekday}:{start}" for weekday, start in slots]},
        follow_redirects=False,
    )


def _series_form(
    group_id,
    draft_id,
    starts_at,
    *,
    slots,
    interval_weeks="1",
    until_date="2027-05-25",
    repeat="on",
    lesson_type="group",
):
    """Штатные поля формы серии (те же имена, что у страницы урока)."""
    return {
        "type": lesson_type,
        "group_id": group_id,
        "draft_id": draft_id,
        "starts_at": starts_at,
        "duration_min": "60",
        "repeat": repeat,
        "interval_weeks": interval_weeks,
        "until_date": until_date,
        "slots": json.dumps(slots),
    }


# --------------------------------------------------------------------------
# Позитивный сценарий
# --------------------------------------------------------------------------


def test_window_card_has_create_button(owner, client, student_factory):
    """На карточке окна — POST-форма «Создать занятия» с полями окна."""
    first = student_factory(tutor_id=owner, first_name="Аня")
    second = student_factory(tutor_id=owner, first_name="Боря")
    draft_id = _draft(owner, [first, second])

    page = client.get(f"/tutor/schedules/{draft_id}/windows?run=1").text

    assert "Создать занятия" in page
    assert (
        f'action="/tutor/schedules/{draft_id}/create-lessons"' in page
    )
    slots = _slots_from_page(page)
    weekday, start_min = slots[0]
    assert weekday == 0
    assert start_min == 1080


def test_button_hidden_for_empty_draft(owner, client):
    """Пустой состав — кнопки создания нет."""
    draft_id = _draft(owner, [])

    page = client.get(f"/tutor/schedules/{draft_id}/windows?run=1").text

    assert "Создать занятия" not in page


def test_full_flow_creates_group_and_series(owner, client, student_factory):
    """Кнопка → группа из состава → страница с предзаполнением → серия."""
    first = student_factory(tutor_id=owner, first_name="Аня")
    second = student_factory(tutor_id=owner, first_name="Боря")
    draft_id = _draft(owner, [first, second], name="Осень")

    windows_page = client.get(f"/tutor/schedules/{draft_id}/windows?run=1").text
    slots = _slots_from_page(windows_page)
    weekday, start_min = slots[0]

    response = _create_lessons(client, draft_id, slots)

    assert response.status_code == 303
    location = response.headers["location"]
    assert location.startswith("/tutor/lessons/new?")
    assert f"draft_id={draft_id}" in location
    assert "slot=0%3A1080" in location

    # Группа создана сразу, с автоименем и всем составом черновика.
    with SessionLocal() as db:
        group = db.query(Group).one()
        group_id = group.id
        assert group.name == "Группа Осень"
        assert group.price_per_lesson is None
        assert group.description is None
        assert group.meeting_url is None
        assert group.color
        members = {
            row.student_id
            for row in db.query(GroupMember).filter_by(group_id=group_id).all()
        }
        assert members == {first, second}

    # Обычная страница (не модалка) с предзаполненной серией.
    page = client.get(location).text
    assert "<h1>Новый урок</h1>" in page
    assert 'role="dialog"' not in page
    assert f'name="draft_id" value="{draft_id}"' in page
    assert group_id in page

    starts_at = _starts_at_value(page)
    assert starts_at
    starts_local = datetime.fromisoformat(starts_at)
    assert starts_local.weekday() == weekday
    assert (starts_local.hour, starts_local.minute) == (
        start_min // 60,
        start_min % 60,
    )
    assert starts_local > datetime.now()

    # Конфиг Alpine: один слот, повтор включён, интервал неделя.
    assert '"repeat": true' in page
    assert '"intervalWeeks": 1' in page
    assert f'"weekday": {weekday}' in page
    assert '"start_time": "18:00"' in page
    assert '"end_time": "19:00"' in page
    assert 'name="until_date"' in page

    # Сохранение штатной серии очищает состав и интервалы, черновик цел.
    until_date = re.search(r'id="lesson-until"[^>]*value="([^"]*)"', page).group(1)
    response = client.post(
        "/tutor/lessons",
        data=_series_form(
            group_id,
            draft_id,
            starts_at,
            slots=[{"weekday": weekday, "start_time": "18:00", "end_time": "19:00"}],
            until_date=until_date or "2027-05-25",
        ),
        follow_redirects=False,
    )
    assert response.status_code == 303

    counts = _counts(draft_id)
    assert counts["series"] == 1
    assert counts["lessons"] > 0
    assert counts["members"] == 0
    assert counts["intervals"] == 0
    # Группа и её состав остаются.
    assert counts["groups"] == 1
    assert counts["group_members"] == 2
    with SessionLocal() as db:
        assert db.get(ScheduleDraft, draft_id) is not None


def test_refusal_keeps_group_and_draft(owner, client, student_factory):
    """Отказ от диалога: группа и состав остаются, уроков нет."""
    student = student_factory(tutor_id=owner)
    draft_id = _draft(owner, [student])

    page = client.get(f"/tutor/schedules/{draft_id}/windows?run=1").text
    slots = _slots_from_page(page)
    weekday, start_min = slots[0]
    response = _create_lessons(client, draft_id, slots)
    assert response.status_code == 303

    counts = _counts(draft_id)
    assert counts["groups"] == 1
    assert counts["group_members"] == 1
    assert counts["members"] == 1
    assert counts["intervals"] == 1
    assert counts["lessons"] == 0
    assert counts["series"] == 0


def test_repeated_clicks_create_new_groups(owner, client, student_factory):
    """Повторный клик создаёт ещё одну группу с тем же составом."""
    student = student_factory(tutor_id=owner)
    draft_id = _draft(owner, [student])

    page = client.get(f"/tutor/schedules/{draft_id}/windows?run=1").text
    slots = _slots_from_page(page)
    weekday, start_min = slots[0]
    _create_lessons(client, draft_id, slots)
    _create_lessons(client, draft_id, slots)

    with SessionLocal() as db:
        names = [group.name for group in db.query(Group).all()]
    assert names == ["Группа Осенний черновик", "Группа Осенний черновик"]


def test_single_lesson_keeps_draft_members(owner, client, student_factory):
    """Одиночный урок (без повтора) состав черновика не трогает."""
    student = student_factory(tutor_id=owner)
    draft_id = _draft(owner, [student])
    page = client.get(f"/tutor/schedules/{draft_id}/windows?run=1").text
    slots = _slots_from_page(page)
    weekday, start_min = slots[0]
    location = _create_lessons(client, draft_id, slots).headers[
        "location"
    ]
    form_page = client.get(location).text
    starts_at = _starts_at_value(form_page)
    group_id = _only_group_id()

    response = client.post(
        "/tutor/lessons",
        data=_series_form(
            group_id,
            draft_id,
            starts_at,
            slots=[{"weekday": weekday, "start_time": "18:00", "end_time": "19:00"}],
            repeat="",
        ),
        follow_redirects=False,
    )
    assert response.status_code == 303

    counts = _counts(draft_id)
    assert counts["lessons"] == 1
    assert counts["series"] == 0
    assert counts["members"] == 1
    assert counts["intervals"] == 1


# --------------------------------------------------------------------------
# Условие очистки: полная недельная серия
# --------------------------------------------------------------------------


def test_incomplete_series_keeps_members(owner, client, student_factory):
    """Нужно 2 занятия в неделю, сохранён один слот — состав остаётся."""
    student = student_factory(tutor_id=owner)
    draft_id = _draft(
        owner,
        [student],
        lessons_per_week=2,
        intervals=((0, 1080, 1140), (2, 1080, 1140)),
    )
    page = client.get(f"/tutor/schedules/{draft_id}/windows?run=1").text
    slots = _slots_from_page(page)
    weekday, start_min = slots[0]
    location = _create_lessons(client, draft_id, slots).headers[
        "location"
    ]
    form_page = client.get(location).text
    starts_at = _starts_at_value(form_page)
    group_id = _only_group_id()

    response = client.post(
        "/tutor/lessons",
        data=_series_form(
            group_id,
            draft_id,
            starts_at,
            slots=[{"weekday": weekday, "start_time": "18:00", "end_time": "19:00"}],
        ),
        follow_redirects=False,
    )
    assert response.status_code == 303

    counts = _counts(draft_id)
    assert counts["series"] == 1
    assert counts["members"] == 1
    assert counts["intervals"] == 2


def test_duplicate_slots_do_not_clear_members(owner, client, student_factory):
    """Дубль одного слота — не полнота: нужно два разных дня."""
    student = student_factory(tutor_id=owner)
    draft_id = _draft(
        owner,
        [student],
        lessons_per_week=2,
        intervals=((0, 1080, 1140), (2, 1080, 1140)),
    )
    page = client.get(f"/tutor/schedules/{draft_id}/windows?run=1").text
    slots = _slots_from_page(page)
    weekday, start_min = slots[0]
    location = _create_lessons(client, draft_id, slots).headers[
        "location"
    ]
    form_page = client.get(location).text
    starts_at = _starts_at_value(form_page)
    group_id = _only_group_id()

    slot = {"weekday": weekday, "start_time": "18:00", "end_time": "19:00"}
    response = client.post(
        "/tutor/lessons",
        data=_series_form(group_id, draft_id, starts_at, slots=[slot, slot]),
        follow_redirects=False,
    )
    assert response.status_code == 303

    counts = _counts(draft_id)
    assert counts["members"] == 1
    assert counts["intervals"] == 2


def test_same_start_different_end_does_not_clear_members(
    owner, client, student_factory
):
    """Слоты с одним началом, но разным концом — не два занятия в неделю.

    `series_generator` игнорирует `end_time` и создаёт дубли уроков на
    одно время, поэтому полнота считается по `(weekday, start_time)`.
    """
    student = student_factory(tutor_id=owner)
    draft_id = _draft(
        owner,
        [student],
        lessons_per_week=2,
        intervals=((0, 1080, 1140), (2, 1080, 1140)),
    )
    page = client.get(f"/tutor/schedules/{draft_id}/windows?run=1").text
    slots = _slots_from_page(page)
    weekday, start_min = slots[0]
    location = _create_lessons(client, draft_id, slots).headers[
        "location"
    ]
    form_page = client.get(location).text
    starts_at = _starts_at_value(form_page)
    group_id = _only_group_id()

    response = client.post(
        "/tutor/lessons",
        data=_series_form(
            group_id,
            draft_id,
            starts_at,
            slots=[
                {"weekday": weekday, "start_time": "18:00", "end_time": "19:00"},
                {"weekday": weekday, "start_time": "18:00", "end_time": "20:00"},
            ],
        ),
        follow_redirects=False,
    )
    assert response.status_code == 303

    counts = _counts(draft_id)
    assert counts["series"] == 1
    assert counts["members"] == 1
    assert counts["intervals"] == 2


def test_changed_group_keeps_draft_members(owner, client, student_factory):
    """Смена цели на другую свою группу — состав черновика не очищается.

    Занятия созданы для учеников другой группы, поэтому переводить
    учеников исходного черновика нельзя, хотя серия полная.
    """
    student = student_factory(tutor_id=owner)
    draft_id = _draft(owner, [student])
    page = client.get(f"/tutor/schedules/{draft_id}/windows?run=1").text
    slots = _slots_from_page(page)
    weekday, start_min = slots[0]
    location = _create_lessons(client, draft_id, slots).headers[
        "location"
    ]
    form_page = client.get(location).text
    starts_at = _starts_at_value(form_page)

    # Другая своя группа с другим учеником — цель формы меняем на неё.
    other_student = student_factory(tutor_id=owner)
    with SessionLocal() as db:
        other_group = Group(tutor_id=owner, name="Другая группа")
        db.add(other_group)
        db.flush()
        db.add(GroupMember(group_id=other_group.id, student_id=other_student))
        db.commit()
        other_group_id = other_group.id

    response = client.post(
        "/tutor/lessons",
        data=_series_form(
            other_group_id,
            draft_id,
            starts_at,
            slots=[{"weekday": weekday, "start_time": "18:00", "end_time": "19:00"}],
        ),
        follow_redirects=False,
    )
    assert response.status_code == 303

    counts = _counts(draft_id)
    assert counts["series"] == 1
    assert counts["members"] == 1
    assert counts["intervals"] == 1


def test_short_series_does_not_clear_members(owner, client, student_factory):
    """Слот после даты окончания не даёт занятия — состав остаётся.

    Серия объявлена на два разных дня, но `until_date` — день начала:
    урок создаётся только по понедельнику, среда после окончания.
    Полнота требует фактического занятия по каждому началу.
    """
    student = student_factory(tutor_id=owner)
    draft_id = _draft(
        owner,
        [student],
        lessons_per_week=2,
        intervals=((0, 1080, 1140), (2, 1080, 1140)),
    )
    page = client.get(f"/tutor/schedules/{draft_id}/windows?run=1").text
    slots = _slots_from_page(page)
    weekday, start_min = slots[0]
    location = _create_lessons(client, draft_id, slots).headers[
        "location"
    ]
    form_page = client.get(location).text
    group_id = _only_group_id()

    # Ближайший строго будущий понедельник — единственный день серии.
    today = date.today()
    monday = today + timedelta(days=(7 - today.weekday()) % 7 or 7)
    starts_at = f"{monday.isoformat()}T18:00"

    response = client.post(
        "/tutor/lessons",
        data=_series_form(
            group_id,
            draft_id,
            starts_at,
            slots=[
                {"weekday": 0, "start_time": "18:00", "end_time": "19:00"},
                {"weekday": 2, "start_time": "18:00", "end_time": "19:00"},
            ],
            until_date=monday.isoformat(),
        ),
        follow_redirects=False,
    )
    assert response.status_code == 303

    counts = _counts(draft_id)
    assert counts["series"] == 1
    assert counts["lessons"] == 1
    assert counts["members"] == 1
    assert counts["intervals"] == 2


def test_long_draft_name_truncates_group_name(owner, client, student_factory):
    """Длинное название черновика не блокирует создание группы.

    Название черновика — до 100 символов, префикс «Группа » добавляет 7;
    автоимя усекается до предела группы с сохранением префикса.
    """
    student = student_factory(tutor_id=owner)
    draft_name = "Я" * 100
    draft_id = _draft(owner, [student], name=draft_name)
    page = client.get(f"/tutor/schedules/{draft_id}/windows?run=1").text
    slots = _slots_from_page(page)
    weekday, start_min = slots[0]

    response = _create_lessons(client, draft_id, slots)

    assert response.status_code == 303
    assert response.headers["location"].startswith("/tutor/lessons/new?")
    with SessionLocal() as db:
        group = db.query(Group).one()
        assert group.name.startswith("Группа ")
        assert len(group.name) == 100
        assert group.name == ("Группа " + draft_name)[:100]


def test_two_week_interval_keeps_members(owner, client, student_factory):
    """Интервал в две недели — не «занятий в неделю»: состав остаётся."""
    student = student_factory(tutor_id=owner)
    draft_id = _draft(owner, [student])
    page = client.get(f"/tutor/schedules/{draft_id}/windows?run=1").text
    slots = _slots_from_page(page)
    weekday, start_min = slots[0]
    location = _create_lessons(client, draft_id, slots).headers[
        "location"
    ]
    form_page = client.get(location).text
    starts_at = _starts_at_value(form_page)
    group_id = _only_group_id()

    response = client.post(
        "/tutor/lessons",
        data=_series_form(
            group_id,
            draft_id,
            starts_at,
            slots=[{"weekday": weekday, "start_time": "18:00", "end_time": "19:00"}],
            interval_weeks="2",
        ),
        follow_redirects=False,
    )
    assert response.status_code == 303

    counts = _counts(draft_id)
    assert counts["members"] == 1
    assert counts["intervals"] == 1


def test_full_two_slot_series_clears_members(owner, client, student_factory):
    """Два разных недельных слота при требовании двух — состав очищается."""
    student = student_factory(tutor_id=owner)
    draft_id = _draft(
        owner,
        [student],
        lessons_per_week=2,
        intervals=((0, 1080, 1140), (2, 1080, 1140)),
    )
    page = client.get(f"/tutor/schedules/{draft_id}/windows?run=1").text
    slots = _slots_from_page(page)
    weekday, start_min = slots[0]
    location = _create_lessons(client, draft_id, slots).headers[
        "location"
    ]
    form_page = client.get(location).text
    starts_at = _starts_at_value(form_page)
    group_id = _only_group_id()

    response = client.post(
        "/tutor/lessons",
        data=_series_form(
            group_id,
            draft_id,
            starts_at,
            slots=[
                {"weekday": weekday, "start_time": "18:00", "end_time": "19:00"},
                {"weekday": 2, "start_time": "18:00", "end_time": "19:00"},
            ],
        ),
        follow_redirects=False,
    )
    assert response.status_code == 303

    counts = _counts(draft_id)
    assert counts["members"] == 0
    assert counts["intervals"] == 0
    with SessionLocal() as db:
        assert db.get(ScheduleDraft, draft_id) is not None


# --------------------------------------------------------------------------
# Ошибки формы и изоляция
# --------------------------------------------------------------------------


def test_validation_error_keeps_group_and_members(owner, client, student_factory):
    """Ошибка формы: страница с ошибкой, группа и состав целы."""
    student = student_factory(tutor_id=owner)
    draft_id = _draft(owner, [student])
    page = client.get(f"/tutor/schedules/{draft_id}/windows?run=1").text
    slots = _slots_from_page(page)
    weekday, start_min = slots[0]
    location = _create_lessons(client, draft_id, slots).headers[
        "location"
    ]
    form_page = client.get(location).text
    group_id = _only_group_id()

    response = client.post(
        "/tutor/lessons",
        data=_series_form(
            group_id,
            draft_id,
            "",
            slots=[{"weekday": weekday, "start_time": "18:00", "end_time": "19:00"}],
        ),
    )

    assert response.status_code == 200
    assert "<h1>Новый урок</h1>" in response.text
    assert "Укажите начало урока." in response.text
    assert f'name="draft_id" value="{draft_id}"' in response.text

    counts = _counts(draft_id)
    assert counts["members"] == 1
    assert counts["intervals"] == 1
    assert counts["lessons"] == 0


def test_foreign_draft_create_lessons_is_404(
    owner, stranger, client, student_factory
):
    """Чужой черновик в scheduling POST — 404, группа не создаётся."""
    student = student_factory(tutor_id=owner)
    draft_id = _draft(owner, [student])

    response = _create_lessons(client, draft_id, [(0, 1080)])

    assert response.status_code == 404
    counts = _counts(draft_id)
    assert counts["groups"] == 0
    assert counts["members"] == 1


def test_missing_draft_create_lessons_is_404(owner, client):
    """Несуществующий черновик — тот же 404."""
    response = _create_lessons(
        client, "00000000-0000-0000-0000-000000000000", [(0, 1080)]
    )
    assert response.status_code == 404


def test_foreign_ids_ignored_by_lesson_form(owner, stranger, client, student_factory):
    """Чужие draft_id/group_id в GET формы игнорируются без раскрытия данных."""
    student = student_factory(tutor_id=owner)
    draft_id = _draft(owner, [student], name="Секретный черновик")
    with SessionLocal() as db:
        group = Group(tutor_id=owner, name="Секретная группа")
        db.add(group)
        db.commit()
        group_id = group.id

    response = client.get(
        "/tutor/lessons/new",
        params={
            "group_id": group_id,
            "draft_id": draft_id,
            "weekday": "0",
            "start_min": "1080",
        },
    )

    assert response.status_code == 200
    page = response.text
    assert "Секретная группа" not in page
    assert "Секретный черновик" not in page
    assert f'name="draft_id" value="{draft_id}"' not in page


def test_foreign_draft_does_not_break_lesson_save(
    owner, stranger, client, student_factory
):
    """Чужой draft_id в POST урока игнорируется: урок сохраняется как обычно.

    В клиент вошёл владелец (`owner`), а `draft_id` принадлежит другому
    репетитору: контекст очистки не разрешается, урок пишется как обычно,
    чужой состав не трогается.
    """
    student = student_factory(tutor_id=owner)
    # `stranger` логинится в клиенте, поэтому возвращаем сессию владельцу.
    client.post(
        "/tutor/login",
        data={"email": "window-lessons@example.com", "password": PASSWORD},
        follow_redirects=False,
    )
    foreign_draft_id = _draft(stranger, [student])

    response = client.post(
        "/tutor/lessons",
        data={
            "type": "individual",
            "student_id": student,
            "draft_id": foreign_draft_id,
            "starts_at": "2027-02-01T10:00",
            "duration_min": "60",
        },
        follow_redirects=False,
    )

    assert response.status_code == 303
    counts = _counts(foreign_draft_id)
    assert counts["lessons"] == 1
    assert counts["members"] == 1
    assert counts["intervals"] == 1


# --------------------------------------------------------------------------
# Предзаполнение: дата старта и дата окончания
# --------------------------------------------------------------------------


def test_start_is_nearest_future_weekday(owner, client, student_factory):
    """Дата начала — ближайший будущий день слота, не в прошлом."""
    student = student_factory(tutor_id=owner)
    # Вторник 10:00–11:00.
    draft_id = _draft(owner, [student], intervals=((1, 600, 660),))
    page = client.get(f"/tutor/schedules/{draft_id}/windows?run=1").text
    slots = _slots_from_page(page)
    weekday, start_min = slots[0]
    location = _create_lessons(client, draft_id, slots).headers[
        "location"
    ]

    form_page = client.get(location).text
    starts_local = datetime.fromisoformat(_starts_at_value(form_page))

    assert starts_local.weekday() == weekday
    assert (starts_local.hour, starts_local.minute) == (
        start_min // 60,
        start_min % 60,
    )
    assert starts_local > datetime.now()
    assert (starts_local - datetime.now()).days < 7


def test_until_is_strict_future_quarter(owner, client, student_factory):
    """Дата окончания — ближайшая строго будущая четверть из настроек."""
    student = student_factory(tutor_id=owner)
    draft_id = _draft(owner, [student])
    page = client.get(f"/tutor/schedules/{draft_id}/windows?run=1").text
    slots = _slots_from_page(page)
    weekday, start_min = slots[0]
    location = _create_lessons(client, draft_id, slots).headers[
        "location"
    ]

    form_page = client.get(location).text
    until_value = re.search(
        r'id="lesson-until"[^>]*value="([^"]*)"', form_page
    ).group(1)

    assert until_value
    until_date = date.fromisoformat(until_value)
    assert until_date > date.today()


def test_empty_quarters_open_form_without_until(owner, client, student_factory):
    """Четверти очищены: форма без даты окончания и без чипов.

    Серия без даты окончания не сохраняется — штатная ошибка, состав
    черновика остаётся нетронутым (сценарий TOCRM-C-639).
    """
    with SessionLocal() as db:
        save_settings(
            db,
            owner,
            {
                "quarter1_end": None,
                "quarter2_end": None,
                "quarter3_end": None,
                "quarter4_end": None,
            },
        )

    student = student_factory(tutor_id=owner)
    draft_id = _draft(owner, [student])
    page = client.get(f"/tutor/schedules/{draft_id}/windows?run=1").text
    slots = _slots_from_page(page)
    weekday, start_min = slots[0]
    location = _create_lessons(client, draft_id, slots).headers[
        "location"
    ]

    form_page = client.get(location).text
    until = re.search(r'id="lesson-until"[^>]*value="([^"]*)"', form_page)
    assert until is not None
    assert until.group(1) == ""
    # Чипов «До конца N четв.» нет: пресетов из пустых настроек не бывает.
    assert "До конца" not in form_page

    group_id = _only_group_id()
    starts_at = _starts_at_value(form_page)
    start_time = f"{start_min // 60:02d}:{start_min % 60:02d}"
    end_time = f"{(start_min + 60) // 60:02d}:{(start_min + 60) % 60:02d}"
    response = client.post(
        "/tutor/lessons",
        data=_series_form(
            group_id,
            draft_id,
            starts_at,
            slots=[
                {"weekday": weekday, "start_time": start_time, "end_time": end_time}
            ],
            until_date="",
        ),
    )

    assert response.status_code == 200
    assert "Укажите дату окончания повтора." in response.text
    counts = _counts(draft_id)
    assert counts["series"] == 0
    assert counts["lessons"] == 0
    assert counts["members"] == 1
    assert counts["intervals"] == 1


def _invalid_month_day() -> str:
    """«ММ-ДД», которого нет в календаре текущего года.

    Форма календаря проверяет только формат, поэтому в настройках может
    оказаться 29 февраля невисокосного года (или 30 февраля): сервис
    обязан пропустить такую дату, а не падать.
    """
    today = date.today()
    return "02-30" if calendar.isleap(today.year) else "02-29"


def test_invalid_quarter_date_does_not_break_window_form(
    owner, client, student_factory
):
    """Несуществующая дата четверти не роняет переход из окна (500 → форма).

    Все четверти выставлены на несуществующий день: предзаполнение не
    находит дату окончания, поле остаётся пустым, но страница открывается.
    """
    invalid = _invalid_month_day()
    with SessionLocal() as db:
        save_settings(
            db,
            owner,
            {
                "quarter1_end": invalid,
                "quarter2_end": invalid,
                "quarter3_end": invalid,
                "quarter4_end": invalid,
            },
        )

    student = student_factory(tutor_id=owner)
    draft_id = _draft(owner, [student])
    page = client.get(f"/tutor/schedules/{draft_id}/windows?run=1").text
    slots = _slots_from_page(page)
    weekday, start_min = slots[0]
    location = _create_lessons(client, draft_id, slots).headers[
        "location"
    ]

    response = client.get(location)

    assert response.status_code == 200
    assert "<h1>Новый урок</h1>" in response.text
    until = re.search(r'id="lesson-until"[^>]*value="([^"]*)"', response.text)
    assert until is not None
    assert until.group(1) == ""


# --------------------------------------------------------------------------
# Каталог окон: проверка набора на сервере (TOCRM-79)
# --------------------------------------------------------------------------


def _draft_with_two_windows(owner, student):
    """Черновик на 2 занятия в неделю с окнами Пн и Ср по 14:00–16:00."""
    return _draft(
        owner,
        [student],
        lessons_per_week=2,
        intervals=((0, 840, 960), (2, 840, 960)),
    )


def test_catalog_accepts_moved_position_inside_window(owner, client, student_factory):
    """Позиция, сдвинутая ползунком внутри окна, — законный набор."""
    student = student_factory(tutor_id=owner)
    draft_id = _draft(owner, [student], intervals=((0, 840, 960),))

    response = _create_lessons(client, draft_id, [(0, 870)])

    assert response.status_code == 303
    assert "slot=0%3A870" in response.headers["location"]


def test_catalog_rejects_start_outside_window(owner, client, student_factory):
    """Старт за пределами позиций окна — 303 в черновик без записи."""
    student = student_factory(tutor_id=owner)
    draft_id = _draft(owner, [student])

    response = _create_lessons(client, draft_id, [(0, 1140)])

    assert response.status_code == 303
    assert response.headers["location"] == (
        f"/tutor/schedules/{draft_id}?run=1&split_error=changed"
    )
    assert _counts(draft_id)["groups"] == 0


def test_catalog_rejects_off_grid_start(owner, client, student_factory):
    """Старт не на пятиминутной сетке — недопустим."""
    student = student_factory(tutor_id=owner)
    draft_id = _draft(owner, [student])

    response = _create_lessons(client, draft_id, [(0, 1081)])

    assert response.status_code == 303
    assert "split_error=changed" in response.headers["location"]
    assert _counts(draft_id)["groups"] == 0


def test_catalog_rejects_two_windows_of_one_day(owner, client, student_factory):
    """Два окна одного дня — не два занятия: день недели не повторяется."""
    student = student_factory(tutor_id=owner)
    draft_id = _draft_with_two_windows(owner, student)

    response = _create_lessons(client, draft_id, [(0, 840), (0, 900)])

    assert response.status_code == 303
    assert "split_error=changed" in response.headers["location"]
    assert _counts(draft_id)["groups"] == 0


def test_catalog_accepts_two_windows_of_different_days(
    owner, client, student_factory
):
    """Полный набор из окон разных дней создаёт группу и ведёт на форму."""
    student = student_factory(tutor_id=owner)
    draft_id = _draft_with_two_windows(owner, student)

    response = _create_lessons(client, draft_id, [(0, 840), (2, 840)])

    assert response.status_code == 303
    location = response.headers["location"]
    assert location.startswith("/tutor/lessons/new?")
    assert "slot=0%3A840" in location
    assert "slot=2%3A840" in location
    assert _counts(draft_id)["groups"] == 1


def test_catalog_slot_set_without_member_ids(owner, client, student_factory):
    """Каталог всего состава шлёт только `slot`: группа из всего состава."""
    first = student_factory(tutor_id=owner, first_name="Аня")
    second = student_factory(tutor_id=owner, first_name="Боря")
    draft_id = _draft(owner, [first, second])

    response = _create_lessons(client, draft_id, [(0, 1080)])

    assert response.status_code == 303
    with SessionLocal() as db:
        group = db.query(Group).one()
        members = {
            row.student_id
            for row in db.query(GroupMember).filter_by(group_id=group.id).all()
        }
    assert members == {first, second}


def test_legacy_weekday_form_still_creates_group(owner, client, student_factory):
    """Страница, открытая до обновления, шлёт `weekday`/`start_min`."""
    student = student_factory(tutor_id=owner)
    draft_id = _draft(owner, [student])

    response = client.post(
        f"/tutor/schedules/{draft_id}/create-lessons",
        data={"weekday": "0", "start_min": "1080"},
        follow_redirects=False,
    )

    assert response.status_code == 303
    location = response.headers["location"]
    assert "weekday=0" in location
    assert "start_min=1080" in location


def test_mixed_forms_are_rejected(owner, client, student_factory):
    """Смешение `slot` и `weekday`/`start_min` — мусор, 404 без записи."""
    student = student_factory(tutor_id=owner)
    draft_id = _draft(owner, [student])

    response = client.post(
        f"/tutor/schedules/{draft_id}/create-lessons",
        data={"slot": "0:1080", "weekday": "0", "start_min": "1080"},
        follow_redirects=False,
    )

    assert response.status_code == 404
    assert _counts(draft_id)["groups"] == 0
