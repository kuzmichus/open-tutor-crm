"""Экран «Предложенные окна» черновика: HTTP-сценарии TOCRM-82.

Проверяем тот же путь, что у пользователя: черновик и интервалы создаются
формами, результат ищется по тексту разметки. Движок не подменяется —
свежий репетитор без уроков и отпусков даёт детерминированный набор.
"""

import pytest

from app.database import SessionLocal
from app.scheduling.models.schedule_draft import ScheduleDraft
from app.scheduling.models.schedule_draft_interval import ScheduleDraftInterval
from app.scheduling.models.schedule_draft_member import ScheduleDraftMember
from app.scheduling.services.plan_view import windows_context

PASSWORD = "Секретный-Пароль-1"

HINT = "Нажмите «Подобрать окна», чтобы увидеть варианты"
NO_INTERVALS = "Сначала добавьте интервалы доступности"
NO_WINDOWS = "Окон не нашлось — ослабьте интервалы или расширьте рабочее время"
HORIZON = "4 недели со следующего понедельника"


@pytest.fixture()
def owner(client, tutor_factory):
    """Репетитор, вошедший в клиент; возвращает его id."""
    tutor_id = tutor_factory(
        email="schedules-plan@example.com", password=PASSWORD
    )
    client.post(
        "/tutor/login",
        data={"email": "schedules-plan@example.com", "password": PASSWORD},
        follow_redirects=False,
    )
    return tutor_id


def _create_draft(client, name="Черновик окон", **overrides):
    """Создаёт черновик формой; возвращает его id."""
    # Минимум 1: сценарии TOCRM-82 проверяют движок на одном участнике.
    # Состояние «меньше минимума» покрывают тесты авторазбиения TOCRM-84.
    data = {
        "name": name,
        "min_members": "1",
        "max_members": "4",
        "duration_min": "60",
        "lessons_per_week": "2",
    }
    data.update(overrides)
    client.post(
        "/tutor/schedules", data=data, headers={"HX-Request": "true"}
    )
    with SessionLocal() as db:
        return (
            db.query(ScheduleDraft)
            .filter_by(name=name)
            .order_by(ScheduleDraft.created_at.desc())
            .first()
            .id
        )


def _add_interval(client, draft_id, weekday, start, end, member_id=None):
    """Добавляет интервал участнику мгновенным действием; возвращает ответ.

    Если участника ещё нет — добавляет первого ученика черновика.
    """
    if member_id is None:
        member_id = _ensure_member(client, draft_id)
    return client.post(
        f"/tutor/schedules/{draft_id}/members/{member_id}/intervals",
        data={"weekday": str(weekday), "start": start, "end": end},
        headers={"HX-Request": "true"},
    )


def _ensure_member(client, draft_id) -> str:
    """Добавляет ученика в черновик (если состав пуст) и возвращает member_id."""
    from app.scheduling.models.schedule_draft_member import ScheduleDraftMember

    with SessionLocal() as db:
        member = (
            db.query(ScheduleDraftMember).filter_by(draft_id=draft_id).first()
        )
        if member is not None:
            return member.id

    from app.student.models.student import Student
    from uuid import uuid4

    with SessionLocal() as db:
        draft = db.get(ScheduleDraft, draft_id)
        student = Student(
            tutor_id=draft.tutor_id, first_name=f"Ученик{uuid4().hex[:6]}"
        )
        db.add(student)
        db.commit()
        student_id = student.id

    client.post(
        f"/tutor/schedules/{draft_id}/members",
        data={"student_id": student_id},
        headers={"HX-Request": "true"},
    )
    with SessionLocal() as db:
        return (
            db.query(ScheduleDraftMember).filter_by(draft_id=draft_id).one().id
        )


# --------------------------------------------------------------------------
# Начальная подсказка и кнопка
# --------------------------------------------------------------------------


def test_page_shows_initial_hint_without_calculation(owner, client):
    """До расчёта — подсказка, горизонта и слотов нет."""
    draft_id = _create_draft(client)

    page = client.get(f"/tutor/schedules/{draft_id}").text

    assert HINT in page
    assert HORIZON not in page
    assert "schedule-plan__slot" not in page


def test_windows_partial_without_run_shows_hint(owner, client):
    """Партиал без `run` — начальная подсказка, движок не нужен."""
    draft_id = _create_draft(client)
    _add_interval(client, draft_id, 0, "18:00", "19:00")

    response = client.get(f"/tutor/schedules/{draft_id}/windows")

    assert response.status_code == 200
    assert HINT in response.text
    assert "Пн, 18:00–19:00" not in response.text
    assert HORIZON not in response.text


def test_button_targets_partial_and_full_page(owner, client):
    """Кнопка — ссылка на страницу с `run` и htmx-запрос партиала."""
    draft_id = _create_draft(client)

    page = client.get(f"/tutor/schedules/{draft_id}").text

    assert "Предложенные окна" in page
    assert 'href="/tutor/schedules/' + draft_id + '?run=1"' in page
    assert (
        'hx-get="/tutor/schedules/' + draft_id + '/windows?run=1"' in page
    )
    assert 'hx-target="#draft-windows"' in page
    assert "Подобрать окна" in page
    assert 'data-lucide="search"' in page


def test_button_stays_available_without_intervals(owner, client):
    """Кнопка не скрывается при пустых интервалах: нажатие даёт подсказку."""
    draft_id = _create_draft(client)
    # Участник без интервалов — состояние «сначала добавьте интервалы»,
    # а не «в черновике нет учеников».
    _ensure_member(client, draft_id)

    page = client.get(f"/tutor/schedules/{draft_id}").text
    response = client.get(
        f"/tutor/schedules/{draft_id}/windows", params={"run": "1"}
    )

    assert "Подобрать окна" in page
    assert response.status_code == 200
    assert NO_INTERVALS in response.text


# --------------------------------------------------------------------------
# Пустые состояния
# --------------------------------------------------------------------------


def test_empty_result_without_intervals(owner, client):
    """Интервалов нет — секция просит их добавить, горизонта нет."""
    draft_id = _create_draft(client)
    _ensure_member(client, draft_id)

    response = client.get(
        f"/tutor/schedules/{draft_id}/windows", params={"run": "1"}
    )

    assert NO_INTERVALS in response.text
    assert 'class="schedule-empty"' in response.text
    assert NO_WINDOWS not in response.text
    assert HORIZON not in response.text


def test_empty_result_with_intervals_explains_reason(owner, client):
    """Интервалы есть, но окно короче занятия — терминальная причина."""
    draft_id = _create_draft(client)
    _add_interval(client, draft_id, 0, "10:00", "10:30")

    response = client.get(
        f"/tutor/schedules/{draft_id}/windows", params={"run": "1"}
    )

    assert "остались 1 без подходящих окон" in response.text
    assert "окно короче длительности занятия" in response.text
    assert 'class="schedule-empty"' in response.text
    assert NO_INTERVALS not in response.text
    # У терминального состояния горизонта нет: расчёт не дал кандидатов.
    assert HORIZON not in response.text


# --------------------------------------------------------------------------
# Результат
# --------------------------------------------------------------------------


def test_partial_with_run_returns_slots(owner, client):
    """Партиал с `run=1` отдаёт слот, горизонт и строку неполноты."""
    draft_id = _create_draft(client)
    _add_interval(client, draft_id, 0, "18:00", "19:00")

    response = client.get(
        f"/tutor/schedules/{draft_id}/windows", params={"run": "1"}
    )

    assert response.status_code == 200
    assert "Пн, 18:00–19:00" in response.text
    assert HORIZON in response.text
    assert "Найдено 1 из 2 занятий в неделю" in response.text
    # Ширина дня — внутренняя метрика ранжирования, в подписи её нет:
    # длительность занятия видна только в строке параметров шапки.
    assert "мин ·" not in response.text


def test_full_page_with_run_without_htmx_shows_result(owner, client):
    """Без JS `?run=1` — полная страница с результатом подбора."""
    draft_id = _create_draft(client)
    _add_interval(client, draft_id, 0, "18:00", "19:00")

    page = client.get(f"/tutor/schedules/{draft_id}?run=1").text

    assert "<h1>" in page
    assert "Пн, 18:00–19:00" in page
    assert HORIZON in page


def test_full_set_has_no_shortfall_line(owner, client):
    """Слотов столько, сколько нужно, — строки о неполноте нет."""
    draft_id = _create_draft(client)
    _add_interval(client, draft_id, 0, "18:00", "19:00")
    _add_interval(client, draft_id, 2, "18:00", "19:00")

    response = client.get(
        f"/tutor/schedules/{draft_id}/windows", params={"run": "1"}
    )

    assert "Пн, 18:00–19:00" in response.text
    assert "Ср, 18:00–19:00" in response.text
    assert "Найдено" not in response.text


def test_shortfall_uses_plural_for_needed_count(owner, client):
    """Склонение — по числу нужных занятий: «из 3 занятий»."""
    draft_id = _create_draft(client, lessons_per_week="3")
    _add_interval(client, draft_id, 0, "18:00", "19:00")
    _add_interval(client, draft_id, 2, "18:00", "19:00")

    response = client.get(
        f"/tutor/schedules/{draft_id}/windows", params={"run": "1"}
    )

    assert "Найдено 2 из 3 занятий в неделю" in response.text


def test_slots_sorted_by_weekday_and_start(owner, client):
    """Слоты идут в порядке `(weekday, start_min)` независимо от ввода."""
    draft_id = _create_draft(client)
    _add_interval(client, draft_id, 2, "18:00", "19:00")
    _add_interval(client, draft_id, 0, "18:00", "19:00")

    response = client.get(
        f"/tutor/schedules/{draft_id}/windows", params={"run": "1"}
    )

    monday = response.text.index("Пн, 18:00–19:00")
    wednesday = response.text.index("Ср, 18:00–19:00")
    assert monday < wednesday


def test_repeat_run_returns_same_set(owner, client):
    """Повторное нажатие пересчитывает тот же детерминированный набор."""
    draft_id = _create_draft(client)
    _add_interval(client, draft_id, 0, "18:00", "19:00")

    first = client.get(
        f"/tutor/schedules/{draft_id}/windows", params={"run": "1"}
    ).text
    second = client.get(
        f"/tutor/schedules/{draft_id}/windows", params={"run": "1"}
    ).text

    assert first == second


def test_engine_not_called_without_run(owner, client, monkeypatch):
    """Обычный GET и сброс не запускают движок — только явное действие."""
    draft_id = _create_draft(client)

    def _fail(*args, **kwargs):
        raise AssertionError("движок вызван без явного запуска")

    monkeypatch.setattr(
        "app.scheduling.services.availability.plan_windows", _fail
    )

    assert client.get(f"/tutor/schedules/{draft_id}").status_code == 200
    assert (
        client.get(f"/tutor/schedules/{draft_id}/windows").status_code == 200
    )


# --------------------------------------------------------------------------
# Сброс секции
# --------------------------------------------------------------------------


def test_interval_add_triggers_schedule_changed(owner, client):
    """Успешное добавление интервала шлёт событие и сбрасывает секцию."""
    draft_id = _create_draft(client)

    response = _add_interval(client, draft_id, 0, "18:00", "19:00")

    assert response.headers["HX-Trigger"] == "schedule-changed"
    reset = client.get(f"/tutor/schedules/{draft_id}/windows").text
    assert HINT in reset


def test_interval_delete_triggers_schedule_changed(owner, client):
    """Успешное удаление интервала тоже сбрасывает секцию."""
    draft_id = _create_draft(client)
    _add_interval(client, draft_id, 0, "18:00", "19:00")
    with SessionLocal() as db:
        interval_id = (
            db.query(ScheduleDraftInterval)
            .filter(ScheduleDraftInterval.member_id.in_(
                db.query(ScheduleDraftMember.id).filter_by(draft_id=draft_id)
            ))
            .one()
            .id
        )
        member_id = (
            db.query(ScheduleDraftMember).filter_by(draft_id=draft_id).one().id
        )

    response = client.post(
        f"/tutor/schedules/{draft_id}/members/{member_id}"
        f"/intervals/{interval_id}/delete",
        headers={"HX-Request": "true"},
    )

    assert response.headers["HX-Trigger"] == "schedule-changed"
    reset = client.get(f"/tutor/schedules/{draft_id}/windows").text
    assert HINT in reset


def test_windows_container_subscribes_to_reset_events(owner, client):
    """Контейнер секции слушает оба события и запрашивает партиал без `run`."""
    draft_id = _create_draft(client)

    page = client.get(f"/tutor/schedules/{draft_id}?run=1").text

    start = page.index('id="draft-windows"')
    container = page[start : page.index(">", start)]
    assert (
        'hx-get="/tutor/schedules/' + draft_id + '/windows"' in container
    )
    assert "schedule-changed from:body" in container
    assert "schedule-saved from:body" in container


def test_member_without_intervals_gives_empty_result_and_local_empty_state(
    owner, client, student_factory
):
    """Участник без интервалов: общий результат пуст, у строки — своя пустота."""
    student_id = student_factory(tutor_id=owner)
    draft_id = _create_draft(client)
    client.post(
        f"/tutor/schedules/{draft_id}/members",
        data={"student_id": student_id},
        headers={"HX-Request": "true"},
    )

    response = client.get(
        f"/tutor/schedules/{draft_id}/windows", params={"run": "1"}
    )

    assert response.status_code == 200
    assert NO_INTERVALS in response.text
    assert NO_WINDOWS not in response.text

    page = client.get(f"/tutor/schedules/{draft_id}").text
    assert "Интервалов пока нет — добавьте день и время." in page


def test_member_change_resets_windows(owner, client, student_factory):
    """Изменение состава сбрасывает результат: состав — вход движка."""
    student_id = student_factory(tutor_id=owner)
    draft_id = _create_draft(client)

    response = client.post(
        f"/tutor/schedules/{draft_id}/members",
        data={"student_id": student_id},
        headers={"HX-Request": "true"},
    )

    assert response.headers["HX-Trigger"] == "schedule-changed"


# --------------------------------------------------------------------------
# Каталог окон (TOCRM-79)
# --------------------------------------------------------------------------


def test_context_has_catalog_instead_of_flat_slots(owner, client):
    """В контексте секции каталог строк, а не прежний плоский `windows_slots`."""
    draft_id = _create_draft(client)
    _add_interval(client, draft_id, 0, "18:00", "19:00")

    with SessionLocal() as db:
        context = windows_context(db, db.get(ScheduleDraft, draft_id), run=True)

    assert "windows_slots" not in context
    assert context["windows_state"] == "single-partial"
    assert [row["value"] for row in context["windows_catalog"]] == ["0:1080"]
    assert context["windows_catalog_limit"] == 2
    assert context["windows_catalog_incomplete"] is True
    assert context["windows_catalog_enabled"] is False


def test_catalog_lists_every_available_weekday(owner, client):
    """Строка каталога есть у каждого дня недели с подходящим окном."""
    draft_id = _create_draft(client)
    for weekday in range(6):
        _add_interval(client, draft_id, weekday, "18:00", "19:00")

    response = client.get(
        f"/tutor/schedules/{draft_id}/windows", params={"run": "1"}
    )

    for label in ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб"):
        assert f"{label}, 18:00–19:00" in response.text
    # Каталог — флажки позиции; прежней формы одного окна больше нет.
    assert 'name="slot"' in response.text
    assert 'name="weekday"' not in response.text


def test_wide_window_shows_window_note(owner, client):
    """Окно шире занятия подписано «окно с … до …»."""
    draft_id = _create_draft(client)
    _add_interval(client, draft_id, 0, "14:00", "16:00")

    response = client.get(
        f"/tutor/schedules/{draft_id}/windows", params={"run": "1"}
    )

    assert "Пн, 14:00–15:00" in response.text
    assert "окно с 14:00 до 16:00" in response.text
    # Позиция двигается ползунком: границы — позиции занятия на сетке 5 минут.
    assert 'type="range"' in response.text
    assert 'min="840" max="900" step="5"' in response.text


def test_slider_bar_is_proportional_to_window(owner, client):
    """Бегунок ползунка — полоска длиной занятия, а не точка.

    Дорожка покрывает окно целиком, ползунок — диапазон допустимых стартов,
    бегунок — долю окна, которую займёт занятие: 60 минут из окна
    14:00–16:00 дают половину ширины ползунка.
    """
    draft_id = _create_draft(client)
    _add_interval(client, draft_id, 0, "14:00", "16:00")

    response = client.get(
        f"/tutor/schedules/{draft_id}/windows", params={"run": "1"}
    )

    # Окно 120 минут, занятие 60 — бегунок занимает 50% ползунка.
    assert "--bar: 50.0%" in response.text


def test_fixed_window_row_has_no_slider(owner, client):
    """Окно равно занятию: ползунка нет, но отрезок окна виден."""
    draft_id = _create_draft(client)
    _add_interval(client, draft_id, 0, "18:00", "19:00")

    response = client.get(
        f"/tutor/schedules/{draft_id}/windows", params={"run": "1"}
    )

    assert 'type="range"' not in response.text
    assert "schedule-catalog__bar" in response.text


def test_incomplete_catalog_hides_create_button(owner, client):
    """Окон меньше занятий в неделю — кнопки создания нет ни при каких флагах."""
    draft_id = _create_draft(client)
    _add_interval(client, draft_id, 0, "18:00", "19:00")

    response = client.get(
        f"/tutor/schedules/{draft_id}/windows", params={"run": "1"}
    )

    assert "Найдено 1 из 2 занятий в неделю" in response.text
    assert "Создать занятия" not in response.text
    # Лимит флагов всё равно прокинут в клиентское состояние.
    assert 'x-data="windowCatalog(2, false)"' in response.text


def test_full_catalog_shows_create_button(owner, client):
    """Полный набор окон — одна кнопка создания на волну."""
    draft_id = _create_draft(client)
    _add_interval(client, draft_id, 0, "18:00", "19:00")
    _add_interval(client, draft_id, 2, "18:00", "19:00")

    response = client.get(
        f"/tutor/schedules/{draft_id}/windows", params={"run": "1"}
    )

    assert "Найдено" not in response.text
    assert "Создать занятия" in response.text
    assert 'x-data="windowCatalog(2, true)"' in response.text


def test_catalog_marks_red_zone_next_to_lesson(
    owner, client, student_factory, lesson_factory
):
    """Край окна, примыкающий к уроку, получает подсказку красной зоны."""
    from datetime import datetime, time

    from app.common.services.tutor_time import today_local, to_utc
    from app.scheduling.services.availability import horizon_days
    from app.tutor.models.tutor import Tutor

    draft_id = _create_draft(client)
    _add_interval(client, draft_id, 0, "19:00", "20:00")
    student_id = student_factory(tutor_id=owner)
    with SessionLocal() as db:
        tutor = db.get(Tutor, owner)
        monday = next(day for day in horizon_days(today_local(tutor)) if day.weekday() == 0)
        starts_at = to_utc(datetime.combine(monday, time(18, 0)), tutor)
    lesson_factory(student_id=student_id, starts_at=starts_at, duration_min=60)

    response = client.get(
        f"/tutor/schedules/{draft_id}/windows", params={"run": "1"}
    )

    assert "У края окна соседнее занятие" in response.text
    assert 'data-red-lead="15"' in response.text

