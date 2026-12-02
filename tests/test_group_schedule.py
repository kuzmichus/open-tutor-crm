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

«Сейчас» зафиксировано фикстурой `frozen_now` (monkeypatch
`now_utc` в сервисе): даты уроков и серий вычисляются относительно
единого снимка, поэтому тесты не зависят от календарной даты запуска
и не покраснеют после прохождения абсолютных дат.
"""

from datetime import UTC, date, datetime, timedelta

import pytest

from app.database import SessionLocal
from app.lesson.models.lesson_series import LessonSeries

PASSWORD = "Секретный-Пароль-1"

@pytest.fixture()
def frozen_now(monkeypatch):
    """Единый снимок «сейчас» для сервиса и вычислений в тесте.

    Сервис сравнивает уроки с реальным `now_utc()` — без фиксации тесты
    ломались бы после прохождения заданных в них абсолютных дат.
    Возвращает aware-момент в UTC.
    """
    now = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)
    import app.lesson.services.group_schedule as group_schedule

    monkeypatch.setattr(group_schedule, "now_utc", lambda: now)
    return now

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

def test_series_slots_sorted_and_labeled(owner, client, frozen_now,
                                         group_factory, lesson_factory):
    """Слоты сортируются по дню недели, заголовок — интервал и дата конца."""
    group_id = group_factory(tutor_id=owner)
    until = frozen_now.date() + timedelta(days=166)
    series_id = _create_series(
        interval_weeks=2,
        until=until,
        slots=[
            {"weekday": 4, "start_time": "18:00", "end_time": "19:00"},
            {"weekday": 0, "start_time": "10:00", "end_time": "11:00"},
        ],
    )
    _series_lesson(lesson_factory, group_id, series_id)

    html = _panel(client, group_id).text
    assert "Раз в 2 недели" in html
    assert f"до {until.strftime('%d.%m.%Y')}" in html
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
    owner, client, frozen_now, group_factory, lesson_factory, weeks, label
):
    """Приписка интервала — правильная русская форма, N=1 — без приписки."""
    group_id = group_factory(tutor_id=owner)
    series_id = _create_series(
        interval_weeks=weeks, until=frozen_now.date() + timedelta(days=166)
    )
    _series_lesson(lesson_factory, group_id, series_id)

    html = _panel(client, group_id).text
    if label is None:
        assert "Раз в" not in html
    else:
        assert label in html

def test_expired_series_hidden_and_today_still_active(
    owner, client, frozen_now, group_factory, lesson_factory
):
    """Истёкшая серия скрыта; `until_date = сегодня` — ещё активна."""
    today = frozen_now.astimezone(UTC).date()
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

def test_local_date_boundary(owner, client, frozen_now, tutor_factory,
                             group_factory, lesson_factory):
    """Граница активности серий — локальная дата педагога, не UTC.

    Педагог в зоне UTC+14: в момент снимка 12:00 UTC его «сегодня» — уже
    следующий день. Серия, закончившаяся «вчера по UTC», для него уже
    истекла, а серия с `until_date` = его локальному «сегодня» ещё
    активна — при сравнении по UTC-дате обе выглядели бы иначе.
    """
    tutor_id = tutor_factory(
        email="schedule-late@example.com", password=PASSWORD,
        timezone="Pacific/Kiritimati",  # UTC+14, без перевода часов
    )
    client.post(
        "/tutor/login",
        data={"email": "schedule-late@example.com", "password": PASSWORD},
        follow_redirects=False,
    )
    # Снимок 2026-12-02 12:00 UTC → локально 2026-12-03 02:00 (+14).
    utc_today = frozen_now.astimezone(UTC).date()
    local_today = utc_today + timedelta(days=1)

    group_id = group_factory(tutor_id=tutor_id)
    # Закончилась «вчера по UTC» = позавчера локально — уже истекла.
    expired = _create_series(until=utc_today)
    _series_lesson(lesson_factory, group_id, expired)
    # Заканчивается сегодня по локальной дате педагога — ещё активна.
    active = _create_series(until=local_today,
                            slots=[{"weekday": 2, "start_time": "12:00",
                                    "end_time": "13:00"}])
    _series_lesson(lesson_factory, group_id, active,
                   starts_at=frozen_now)

    html = _panel(client, group_id).text
    assert f"до {utc_today.strftime('%d.%m.%Y')}" not in html
    assert f"до {local_today.strftime('%d.%m.%Y')}" in html

def test_series_shown_despite_lesson_statuses(
    owner, client, frozen_now, group_factory, lesson_factory
):
    """Статусы уроков серии не фильтруются: серия остаётся активной."""
    group_id = group_factory(tutor_id=owner)
    series_id = _create_series(until=frozen_now.date() + timedelta(days=166))
    _series_lesson(lesson_factory, group_id, series_id, status="cancelled")
    _series_lesson(lesson_factory, group_id, series_id, status="completed")

    html = _panel(client, group_id).text
    assert "до" in html

def test_multiple_series_order_and_no_duplicate_blocks(
    owner, client, frozen_now, group_factory, lesson_factory
):
    """Серии — отдельные блоки по порядку создания (старые сверху); два
    урока одной серии не создают второй блок."""
    group_id = group_factory(tutor_id=owner)
    until_a = frozen_now.date() + timedelta(days=166)
    until_b = frozen_now.date() + timedelta(days=242)
    older = _create_series(
        until=until_a,
        created_at=frozen_now - timedelta(days=31),
    )
    newer = _create_series(
        until=until_b,
        slots=[{"weekday": 2, "start_time": "12:00", "end_time": "13:00"}],
        created_at=frozen_now - timedelta(days=12),
    )
    _series_lesson(lesson_factory, group_id, older,
                   starts_at=frozen_now - timedelta(days=25))
    _series_lesson(lesson_factory, group_id, older,
                   starts_at=frozen_now - timedelta(days=18))
    _series_lesson(lesson_factory, group_id, newer)

    html = _panel(client, group_id).text
    first, second = (html.index(f"до {until_a.strftime('%d.%m.%Y')}"),
                     html.index(f"до {until_b.strftime('%d.%m.%Y')}"))
    assert first < second  # старая серия сверху
    assert html.count(f"до {until_a.strftime('%d.%m.%Y')}") == 1  # блок — один

def test_same_slot_in_two_series_not_deduplicated(
    owner, client, frozen_now, group_factory, lesson_factory
):
    """Одинаковый слот в двух сериях показывается дважды — это правда
    данных, дедупликации между сериями нет."""
    group_id = group_factory(tutor_id=owner)
    slots = [{"weekday": 0, "start_time": "10:00", "end_time": "11:00"}]
    for age in (2, 1):
        series_id = _create_series(
            until=frozen_now.date() + timedelta(days=166), slots=slots,
            created_at=frozen_now - timedelta(days=age),
        )
        _series_lesson(lesson_factory, group_id, series_id)

    html = _panel(client, group_id).text
    assert html.count("10:00–11:00") == 2

# --------------------------------------------------------------------------
# Ближайшее занятие
# --------------------------------------------------------------------------

def test_next_lesson_is_earliest_future_planned(
    owner, client, frozen_now, group_factory, lesson_factory
):
    """Ближайшее занятие — ранний `planned`-урок в будущем; строка
    кликабельна и открывает модалку урока во втором слое."""
    group_id = group_factory(tutor_id=owner)
    later_day = frozen_now + timedelta(days=18, hours=3)
    earlier_day = frozen_now + timedelta(days=8, hours=3)
    lesson_factory(group_id=group_id, status="planned", price=None,
                   starts_at=later_day)
    earlier = lesson_factory(group_id=group_id, status="planned", price=None,
                             starts_at=earlier_day)

    html = _panel(client, group_id).text
    assert earlier_day.strftime("%d.%m.%Y") in html
    assert later_day.strftime("%d.%m.%Y") not in html
    assert f'hx-get="/tutor/lessons/{earlier}/edit"' in html
    assert 'hx-target="#modal-lesson"' in html
    assert "Запланирован" in html

@pytest.mark.parametrize(
    "status", ["cancelled", "rescheduled", "completed"]
)
def test_next_lesson_excludes_other_statuses(
    owner, client, frozen_now, group_factory, lesson_factory, status
):
    """Отменённые, перенесённые и проведённые уроки не подходят."""
    group_id = group_factory(tutor_id=owner)
    lesson_factory(group_id=group_id, status=status, price=None,
                   starts_at=frozen_now + timedelta(days=8, hours=3))

    html = _panel(client, group_id).text
    assert "Ближайшее занятие" in html
    assert 'hx-get="/tutor/lessons/' not in html

def test_next_lesson_excludes_past_and_current(
    owner, client, frozen_now, group_factory, lesson_factory
):
    """Уроки в прошлом, начавшиеся час назад и ровно сейчас не подходят:
    граница — строгое `starts_at > now`."""
    group_id = group_factory(tutor_id=owner)
    lesson_factory(group_id=group_id, status="planned", price=None,
                   starts_at=frozen_now - timedelta(days=30))
    lesson_factory(group_id=group_id, status="planned", price=None,
                   starts_at=frozen_now - timedelta(hours=1))
    lesson_factory(group_id=group_id, status="planned", price=None,
                   starts_at=frozen_now)  # starts_at == now — исключён

    html = _panel(client, group_id).text
    assert "Ближайшее занятие" in html
    assert 'hx-get="/tutor/lessons/' not in html
    assert '<p class="group-schedule__empty">—</p>' in html

def test_next_lesson_starts_a_minute_after_now(
    owner, client, frozen_now, group_factory, lesson_factory
):
    """Урок, начинающийся через минуту после снимка, — ближайший."""
    group_id = group_factory(tutor_id=owner)
    soon = frozen_now + timedelta(minutes=1)
    lesson = lesson_factory(group_id=group_id, status="planned", price=None,
                            starts_at=soon)

    html = _panel(client, group_id).text
    assert f'hx-get="/tutor/lessons/{lesson}/edit"' in html

def test_empty_states_are_independent(owner, client, frozen_now,
                                      group_factory, lesson_factory):
    """Группа без серий, но с будущим одиночным уроком: заглушка +
    ближайшее занятие; без серий и без уроков — заглушка и «—»."""
    group_id = group_factory(tutor_id=owner)
    future = frozen_now + timedelta(days=8, hours=3)
    lesson_factory(group_id=group_id, status="planned", price=None,
                   starts_at=future)

    html = _panel(client, group_id).text
    assert "У группы пока нет расписания." in html
    assert future.strftime("%d.%m.%Y") in html

    empty_group = group_factory(tutor_id=owner)
    html = _panel(client, empty_group).text
    assert "У группы пока нет расписания." in html
    assert "Ближайшее занятие" in html
    assert '<p class="group-schedule__empty">—</p>' in html

def test_series_without_next_lesson(owner, client, frozen_now,
                                    group_factory, lesson_factory):
    """Есть серия, но ближайшего занятия нет: слоты показаны и «—»."""
    group_id = group_factory(tutor_id=owner)
    series_id = _create_series(until=frozen_now.date() + timedelta(days=166))
    _series_lesson(lesson_factory, group_id, series_id, status="completed",
                   starts_at=frozen_now - timedelta(days=30))

    html = _panel(client, group_id).text
    assert "10:00–11:00" in html
    assert '<p class="group-schedule__empty">—</p>' in html

# --------------------------------------------------------------------------
# Время, доступ и слот модалки
# --------------------------------------------------------------------------

def test_owner_panel_keeps_wall_clock_times(owner, client, frozen_now,
                                            group_factory, lesson_factory):
    """Настенное время слотов зоны педагога не сдвигается (зона UTC)."""
    group_id = group_factory(tutor_id=owner)
    series_id = _create_series(
        until=frozen_now.date() + timedelta(days=166),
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
