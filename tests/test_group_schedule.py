"""Вкладка «Расписание» модалки управления группой (TOCRM-86).

Панель приходит отдельным GET-маршрутом `/tutor/groups/{id}/schedule`
(паттерн панели занятий), поэтому поведение проверяется по этому
маршруту тем же путём, что у пользователя: слоты активных серий,
«Ближайшее занятие» и изоляция по репетитору — по тексту ответа и
htmx-атрибутам.

Серии создаются напрямую через `LessonSeries` (панель расписания их
только читает), уроки — фабрикой `lesson_factory`. Время слотов —
настенное «HH:MM» зоны педагога: тесты с зоной UTC проверяют, что оно
не сдвигается.
"""

from datetime import UTC, date, datetime, timedelta

import pytest

from app.database import SessionLocal
from app.lesson.models.lesson_series import LessonSeries

PASSWORD = "Секретный-Пароль-1"

@pytest.fixture()
def owner(client, tutor_factory):
    """Репетитор с зоной UTC, вошедший в клиент; возвращает его id."""
    tutor_id = tutor_factory(
        email="group-schedule@example.com", password=PASSWORD, timezone="UTC"
    )
    client.post(
        "/tutor/login",
        data={"email": "group-schedule@example.com", "password": PASSWORD},
        follow_redirects=False,
    )
    return tutor_id

def _create_series(*, interval_weeks=1, until=None, slots=None, created_at=None):
    """Серия напрямую в БД (панель её только читает); возвращает id."""
    values = {
        "slots": slots or [{"weekday": 0, "start_time": "10:00", "end_time": "11:00"}],
        "interval_weeks": interval_weeks,
        "until_date": until,
    }
    if created_at is not None:
        # Порядок блоков «старые сверху» задаём явно: две серии в одном
        # тесте могут получить одинаковый now() с точностью до тиков.
        values["created_at"] = created_at
        values["updated_at"] = created_at
    with SessionLocal() as db:
        series = LessonSeries(**values)
        db.add(series)
        db.commit()
        return series.id

def _series_lesson(lesson_factory, group_id, series_id, *, status="planned", **extra):
    """Урок, привязывающий серию к группе."""
    return lesson_factory(
        group_id=group_id, status=status, price=None, series_id=series_id, **extra
    )

def _panel(client, group_id):
    return client.get(f"/tutor/groups/{group_id}/schedule")

# --------------------------------------------------------------------------
# Слоты активных серий
# --------------------------------------------------------------------------

def test_series_slots_sorted_and_labeled(owner, client, group_factory, lesson_factory):
    """Слоты сортируются по дню недели, заголовок — интервал и дата конца."""
    group_id = group_factory(tutor_id=owner)
    series_id = _create_series(
        interval_weeks=2,
        until=date(2027, 5, 17),
        slots=[
            {"weekday": 4, "start_time": "18:00", "end_time": "19:00"},
            {"weekday": 0, "start_time": "10:00", "end_time": "11:00"},
        ],
    )
    _series_lesson(lesson_factory, group_id, series_id)

    html = _panel(client, group_id).text
    assert "Раз в 2 недели" in html
    assert "до 17.05.2027" in html
    assert html.index("Пн") < html.index("Пт")
    assert "10:00–11:00" in html
    assert "18:00–19:00" in html

@pytest.mark.parametrize(
    ("weeks", "label"),
    [
        (1, None),  # еженедельная — без приписки
        (2, "Раз в 2 недели"),
        (3, "Раз в 3 недели"),
        (5, "Раз в 5 недель"),
    ],
)
def test_interval_label_by_weeks(
    owner, client, group_factory, lesson_factory, weeks, label
):
    """Приписка интервала — правильная русская форма, N=1 — без приписки."""
    group_id = group_factory(tutor_id=owner)
    series_id = _create_series(interval_weeks=weeks, until=date(2027, 5, 17))
    _series_lesson(lesson_factory, group_id, series_id)

    html = _panel(client, group_id).text
    if label is None:
        assert "Раз в" not in html
    else:
        assert label in html

def test_expired_series_hidden_and_today_still_active(
    owner, client, group_factory, lesson_factory
):
    """Истёкшая серия скрыта; `until_date = сегодня` — ещё активна."""
    today = datetime.now(UTC).astimezone(UTC).date()
    group_id = group_factory(tutor_id=owner)

    expired = _create_series(until=today - timedelta(days=1))
    _series_lesson(lesson_factory, group_id, expired)
    html = _panel(client, group_id).text
    assert "У группы пока нет расписания." in html

    active = _create_series(until=today)
    _series_lesson(lesson_factory, group_id, active)
    html = _panel(client, group_id).text
    assert "У группы пока нет расписания." not in html
    assert "до" in html

def test_series_shown_despite_lesson_statuses(
    owner, client, group_factory, lesson_factory
):
    """Статусы уроков серии не фильтруются: серия остаётся активной."""
    group_id = group_factory(tutor_id=owner)
    series_id = _create_series(until=date(2027, 5, 17))
    _series_lesson(lesson_factory, group_id, series_id, status="cancelled")
    _series_lesson(lesson_factory, group_id, series_id, status="completed")

    html = _panel(client, group_id).text
    assert "до 17.05.2027" in html

def test_multiple_series_order_and_no_duplicate_blocks(
    owner, client, group_factory, lesson_factory
):
    """Серии — отдельные блоки по порядку создания (старые сверху); два
    урока одной серии не создают второй блок."""
    group_id = group_factory(tutor_id=owner)
    older = _create_series(
        until=date(2027, 5, 17),
        created_at=datetime(2026, 11, 1, tzinfo=UTC),
    )
    newer = _create_series(
        until=date(2027, 8, 1),
        slots=[{"weekday": 2, "start_time": "12:00", "end_time": "13:00"}],
        created_at=datetime(2026, 11, 20, tzinfo=UTC),
    )
    _series_lesson(lesson_factory, group_id, older,
                   starts_at=datetime(2026, 12, 7, 10, 0, tzinfo=UTC))
    _series_lesson(lesson_factory, group_id, older,
                   starts_at=datetime(2026, 12, 14, 10, 0, tzinfo=UTC))
    _series_lesson(lesson_factory, group_id, newer)

    html = _panel(client, group_id).text
    assert html.index("до 17.05.2027") < html.index("до 01.08.2027")
    assert html.count("до 17.05.2027") == 1  # блок серии — один

def test_same_slot_in_two_series_not_deduplicated(
    owner, client, group_factory, lesson_factory
):
    """Одинаковый слот в двух сериях показывается дважды — это правда
    данных, дедупликации между сериями нет."""
    group_id = group_factory(tutor_id=owner)
    slots = [{"weekday": 0, "start_time": "10:00", "end_time": "11:00"}]
    for created_day in (1, 2):
        series_id = _create_series(
            until=date(2027, 5, 17), slots=slots,
            created_at=datetime(2026, 12, created_day, tzinfo=UTC),
        )
        _series_lesson(lesson_factory, group_id, series_id)

    html = _panel(client, group_id).text
    assert html.count("10:00–11:00") == 2

# --------------------------------------------------------------------------
# Ближайшее занятие
# --------------------------------------------------------------------------

def test_next_lesson_is_earliest_future_planned(
    owner, client, group_factory, lesson_factory
):
    """Ближайшее занятие — ранний `planned`-урок в будущем; строка
    кликабельна и открывает модалку урока во втором слое."""
    group_id = group_factory(tutor_id=owner)
    lesson_factory(group_id=group_id, status="planned", price=None,
                   starts_at=datetime(2026, 12, 20, 15, 0, tzinfo=UTC))
    earlier = lesson_factory(group_id=group_id, status="planned", price=None,
                             starts_at=datetime(2026, 12, 10, 15, 0, tzinfo=UTC))

    html = _panel(client, group_id).text
    assert "10.12.2026" in html
    assert "20.12.2026" not in html
    assert f'hx-get="/tutor/lessons/{earlier}/edit"' in html
    assert 'hx-target="#modal-lesson"' in html
    assert "Запланирован" in html

@pytest.mark.parametrize(
    ("status", "starts_at"),
    [
        ("cancelled", datetime(2026, 12, 10, 15, 0, tzinfo=UTC)),
        ("rescheduled", datetime(2026, 12, 10, 15, 0, tzinfo=UTC)),
        ("completed", datetime(2026, 12, 10, 15, 0, tzinfo=UTC)),
        ("planned", datetime(2020, 1, 10, 15, 0, tzinfo=UTC)),  # в прошлом
        ("planned", datetime.now(UTC) - timedelta(hours=1)),  # начался
    ],
)
def test_next_lesson_excludes_unsuitable(
    owner, client, group_factory, lesson_factory, status, starts_at
):
    """Отменённые, перенесённые, прошедшие и начавшиеся уроки не подходят."""
    group_id = group_factory(tutor_id=owner)
    lesson_factory(group_id=group_id, status=status, price=None,
                   starts_at=starts_at)

    html = _panel(client, group_id).text
    assert "Ближайшее занятие" in html
    assert 'hx-get="/tutor/lessons/' not in html

def test_empty_states_are_independent(owner, client, group_factory,
                                      lesson_factory):
    """Группа без серий, но с будущим одиночным уроком: заглушка +
    ближайшее занятие; без серий и без уроков — заглушка и «—»."""
    group_id = group_factory(tutor_id=owner)
    lesson_factory(group_id=group_id, status="planned", price=None,
                   starts_at=datetime(2026, 12, 10, 15, 0, tzinfo=UTC))

    html = _panel(client, group_id).text
    assert "У группы пока нет расписания." in html
    assert "10.12.2026" in html

    empty_group = group_factory(tutor_id=owner)
    html = _panel(client, empty_group).text
    assert "У группы пока нет расписания." in html
    assert "Ближайшее занятие" in html
    assert '<p class="group-schedule__empty">—</p>' in html

def test_series_without_next_lesson(owner, client, group_factory,
                                    lesson_factory):
    """Есть серия, но ближайшего занятия нет: слоты показаны и «—»."""
    group_id = group_factory(tutor_id=owner)
    series_id = _create_series(until=date(2027, 5, 17))
    _series_lesson(lesson_factory, group_id, series_id, status="completed",
                   starts_at=datetime(2020, 1, 10, 10, 0, tzinfo=UTC))

    html = _panel(client, group_id).text
    assert "10:00–11:00" in html
    assert '<p class="group-schedule__empty">—</p>' in html

# --------------------------------------------------------------------------
# Время, доступ и слот модалки
# --------------------------------------------------------------------------

def test_owner_panel_keeps_wall_clock_times(owner, client, group_factory,
                                            lesson_factory):
    """Настенное время слотов зоны педагога не сдвигается (зона UTC)."""
    group_id = group_factory(tutor_id=owner)
    series_id = _create_series(
        until=date(2027, 5, 17),
        slots=[{"weekday": 5, "start_time": "23:30", "end_time": "23:59"}],
    )
    _series_lesson(lesson_factory, group_id, series_id)

    assert "23:30–23:59" in _panel(client, group_id).text

def test_other_tutor_group_404(owner, client, tutor_factory, group_factory):
    """Чужая и несуществующая группы неразличимы — 404."""
    foreign_tutor = tutor_factory(email="schedule-other@example.com")
    foreign = group_factory(tutor_id=foreign_tutor)

    assert _panel(client, foreign).status_code == 404
    assert _panel(client, "missing-id").status_code == 404

def test_requires_login(client, group_factory):
    """Без сессии — редирект на вход, панель не отдаётся."""
    group_id = group_factory()
    response = client.get(f"/tutor/groups/{group_id}/schedule",
                          follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"].startswith("/tutor/login")

def test_manage_modal_slot_attributes(owner, client, group_factory):
    """Слот вкладки «Расписание» — GET-панель со всеми htmx-атрибутами."""
    group_id = group_factory(tutor_id=owner)
    html = client.get(f"/tutor/groups/{group_id}/edit").text

    assert f'hx-get="/tutor/groups/{group_id}/schedule"' in html
    assert 'hx-trigger="load, lesson-saved from:body"' in html
    assert 'hx-target="this"' in html
    assert 'hx-swap="outerHTML"' in html

def test_panel_fragment_keeps_refresh_subscription(owner, client,
                                                   group_factory):
    """Корень панели хранит `lesson-saved` и `hx-get`, но без `load` —
    подмена не рвёт подписку и не зацикливает загрузку."""
    group_id = group_factory(tutor_id=owner)
    html = _panel(client, group_id).text

    assert f'hx-get="/tutor/groups/{group_id}/schedule"' in html
    assert 'hx-trigger="lesson-saved from:body"' in html
    assert 'hx-trigger="load' not in html
    # Панель не содержит полей формы — не участвует в POST модалки.
    assert "<input" not in html
    assert "<form" not in html
