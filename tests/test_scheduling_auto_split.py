"""Авторазбиение черновика расписания на группы (TOCRM-84).

Три уровня проверки:

- unit-тесты чистого движка `plan_next_group`: порядок выбора, делимость
  остатка, ранги узкости, полная неделя важнее частичной, эвристика
  13–20 и терминальные исходы;
- адаптер `split_snapshot`: пригодность и причины исключения по стадиям,
  учёт недоступности и занятости;
- HTTP-сценарии: матрица состояний секции, структурная проверка POST
  «Создать занятия», полный цикл из трёх групп с адресной очисткой,
  предзаполнение формы урока и изоляция по репетитору.

Тесты идут тем же путём, что пользователь: черновик и интервалы
создаются в БД, результат ищется по тексту разметки, серия сохраняется
штатными полями формы урока.
"""

import json
import re
from datetime import UTC, date, datetime, time, timedelta

import pytest
from sqlalchemy import select

from app.common.services.tutor_time import today_local
from app.database import SessionLocal
from app.group.models.group import Group
from app.group.models.group_member import GroupMember
from app.lesson.models.lesson import Lesson
from app.scheduling.models.schedule_draft import ScheduleDraft
from app.scheduling.models.schedule_draft_interval import ScheduleDraftInterval
from app.scheduling.models.schedule_draft_member import ScheduleDraftMember
from app.scheduling.services.availability import horizon_days
from app.scheduling.services.plan_next_group import (
    MAX_ELIGIBLE,
    _remainder_divisible,
    plan_next_group,
)
from app.scheduling.services.split_data import split_snapshot
from app.scheduling.services.split_exclusion import (
    ALL_DATES_UNAVAILABLE,
    ALL_WINDOWS_BUSY,
    NO_COMMON_TIME,
    NO_INTERVALS,
    NO_WORKDAY_WINDOW,
    WINDOW_TOO_SHORT,
)
from app.scheduling.services.split_params import SplitParams
from app.scheduling.services.split_plan import (
    LIMIT_SMALL_WEEK,
    LIMIT_TINY,
)
from app.student.models.student import Student
from app.tutor.models.tutor import Tutor
from app.tutor.services.settings import save_settings
from app.unavailability.models.unavailability import TutorUnavailability

PASSWORD = "Секретный-Пароль-1"

# Понедельник горизонта для чистых тестов движка: дата не важна, важны
# дни недели и четыре недели горизонта.
HORIZON_MONDAY = date(2026, 10, 12)

SPLIT_ERROR = "Состав или окна изменились — проверьте предложение ещё раз"
TERMINAL_HINT = (
    "Дальше авторазбиение не продвинется: исправьте интервалы или параметры"
)


@pytest.fixture()
def owner(client, tutor_factory):
    """Репетитор, вошедший в клиент; возвращает его id."""
    tutor_id = tutor_factory(
        email="auto-split@example.com", password=PASSWORD
    )
    client.post(
        "/tutor/login",
        data={"email": "auto-split@example.com", "password": PASSWORD},
        follow_redirects=False,
    )
    return tutor_id


@pytest.fixture()
def stranger(client, tutor_factory):
    """Чужой репетитор, вошедший в клиент."""
    tutor_id = tutor_factory(
        email="auto-split-other@example.com", password=PASSWORD
    )
    client.post(
        "/tutor/login",
        data={"email": "auto-split-other@example.com", "password": PASSWORD},
        follow_redirects=False,
    )
    return tutor_id


# --------------------------------------------------------------------------
# Помощники: БД, разметка и сохранение серии
# --------------------------------------------------------------------------


def _students(tutor_id, count, prefix="Ученик"):
    """Создаёт `count` учеников одним коммитом; возвращает id по порядку."""
    with SessionLocal() as db:
        ids = []
        for index in range(count):
            student = Student(
                tutor_id=tutor_id, first_name=f"{prefix}{index + 1:02d}"
            )
            db.add(student)
            db.flush()
            ids.append(student.id)
        db.commit()
    return ids


def _draft(
    tutor_id,
    intervals_by_student,
    *,
    name="Черновик разбиения",
    min_members=1,
    max_members=4,
    lessons_per_week=1,
    duration_min=60,
):
    """Черновик с составом и интервалами напрямую в БД.

    `intervals_by_student` — словарь `student_id -> ((weekday, start, end), …)`.
    Ученик с пустым кортежем попадает в состав без интервалов.
    """
    with SessionLocal() as db:
        draft = ScheduleDraft(
            tutor_id=tutor_id,
            name=name,
            min_members=min_members,
            max_members=max_members,
            duration_min=duration_min,
            lessons_per_week=lessons_per_week,
        )
        db.add(draft)
        db.flush()
        for student_id, intervals in intervals_by_student.items():
            member = ScheduleDraftMember(
                draft_id=draft.id, student_id=student_id
            )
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


def _windows(client, draft_id, **params):
    """Партиал секции окон с явным запуском."""
    return client.get(
        f"/tutor/schedules/{draft_id}/windows", params={"run": "1", **params}
    )


def _hidden_values(page, name):
    """Значения скрытых полей формы по имени (атрибуты могут быть на разных строках)."""
    return re.findall(rf'name="{name}"\s+value="([^"]*)"', page)


def _group_form(page):
    """`member_ids` и `slot` из формы «Создать занятия» подгруппы."""
    return _hidden_values(page, "member_ids"), _hidden_values(page, "slot")


def _form_data(pairs):
    """Повторяющиеся поля формы как dict-список (TestClient не берёт пары).

    `httpx`-клиент в этом окружении не отправляет `data=[(name, value), …]`
    как повторяющиеся поля, поэтому собираем словарь со списками значений.
    """
    result = {}
    for name, value in pairs:
        result.setdefault(name, []).append(value)
    return result


def _submit_window_form(client, draft_id, page):
    """Отправляет форму «Создать занятия» с текущей страницы.

    Каталог шлёт повторяющиеся `slot`; подгруппа добавляет `member_ids`.
    Одиночный план — тот же каталог без скрытых id, поэтому `weekday` и
    `start_min` в разметке больше нет.
    """
    member_ids, slots = _group_form(page)
    assert slots, "в каталоге нет флажков slot"
    pairs = [("slot", value) for value in slots]
    pairs.extend(("member_ids", value) for value in member_ids)
    data = _form_data(pairs)
    return client.post(
        f"/tutor/schedules/{draft_id}/create-lessons",
        data=data,
        follow_redirects=False,
    )


def _form_config(page):
    """Alpine-конфиг формы урока (`data-config`): слоты и повтор."""
    match = re.search(r"data-config='(.*?)'", page, re.S)
    assert match is not None, "формы урока с конфигом нет"
    return json.loads(match.group(1))


def _input_value(page, element_id):
    """Значение поля формы по `id`."""
    match = re.search(rf'id="{element_id}"[^>]*value="([^"]*)"', page)
    assert match is not None, f"поля {element_id} нет"
    return match.group(1)


def _named_value(page, name):
    """Значение скрытого поля формы по имени (у `draft_id` нет id)."""
    match = re.search(rf'name="{name}" value="([^"]*)"', page)
    assert match is not None, f"поля {name} нет"
    return match.group(1)


def _latest_group_id():
    """id последней созданной группы (селект цели рисуется Alpine-биндингом)."""
    with SessionLocal() as db:
        group = db.query(Group).order_by(Group.created_at.desc()).first()
        assert group is not None
        return group.id


def _save_series(client, location):
    """Открывает форму урока и сохраняет полную недельную серию.

    Слоты, повтор, дату окончания и скрытые `member_ids` берём из самой
    страницы — так тест повторяет отправку браузера. Пустой список
    `member_ids` в разметке означает старый режим: поле не отправляется,
    и очистка идёт по всему составу.
    """
    form_page = client.get(location).text
    config = _form_config(form_page)
    data = {
        "type": "group",
        "group_id": _latest_group_id(),
        "draft_id": _named_value(form_page, "draft_id"),
        "starts_at": _input_value(form_page, "lesson-starts-at"),
        "duration_min": "60",
        "repeat": "on" if config["repeat"] else "",
        "interval_weeks": str(config["intervalWeeks"] or 1),
        "until_date": _input_value(form_page, "lesson-until"),
        "slots": json.dumps(config["slots"]),
    }
    member_ids = _hidden_values(form_page, "member_ids")
    if member_ids:
        data["member_ids"] = member_ids
    return client.post("/tutor/lessons", data=data, follow_redirects=False)


def _draft_members(draft_id):
    """id учеников, оставшихся в черновике."""
    with SessionLocal() as db:
        return set(
            db.scalars(
                select(ScheduleDraftMember.student_id).where(
                    ScheduleDraftMember.draft_id == draft_id
                )
            ).all()
        )


def _counts():
    """Число групп, членств и уроков в тестовой БД."""
    with SessionLocal() as db:
        return {
            "groups": db.query(Group).count(),
            "group_members": db.query(GroupMember).count(),
            "lessons": db.query(Lesson).count(),
        }


# --------------------------------------------------------------------------
# Чистый движок
# --------------------------------------------------------------------------


def _free(weekdays, *, start=HORIZON_MONDAY, weeks=4):
    """Свободные окна горизонта по шаблону дней недели."""
    result = {}
    for week in range(weeks):
        for offset in range(7):
            day = start + timedelta(days=week * 7 + offset)
            spans = weekdays.get(day.weekday())
            if spans:
                result[day] = tuple(spans)
    return result


def _plan(members, params):
    """Запуск движка по описанию `student_id -> {weekday: (spans,)}`."""
    templates = {
        student_id: dict(weekdays) for student_id, weekdays in members.items()
    }
    free = {
        student_id: _free(weekdays) for student_id, weekdays in members.items()
    }
    return plan_next_group(params, list(members), templates, free)


def _params(**overrides):
    values = {
        "min_members": 1,
        "max_members": 3,
        "lessons_per_week": 1,
        "duration_min": 60,
    }
    values.update(overrides)
    return SplitParams(**values)


def test_remainder_divisible_matches_spec_examples():
    """Остаток 5 неделим при 3–4, а 0, 6 и 8 — делимы."""
    assert _remainder_divisible(5, 3, 4) is False
    assert _remainder_divisible(0, 3, 4) is True
    assert _remainder_divisible(6, 3, 4) is True
    assert _remainder_divisible(8, 3, 4) is True


def test_full_week_beats_larger_partial_group():
    """Полная неделя подгруппы важнее большего размера с частичной."""
    members = {
        "a": {0: ((1080, 1140),), 2: ((1080, 1140),)},
        "b": {0: ((1080, 1140),), 2: ((1080, 1140),)},
        "c": {0: ((1080, 1140),)},
    }

    plan = _plan(
        members,
        _params(min_members=2, max_members=3, lessons_per_week=2),
    )

    assert plan.member_ids == ("a", "b")
    assert plan.full_week is True
    assert plan.remaining == ("c",)


def test_divisible_remainder_beats_larger_size():
    """При 9 пригодных группа из 3 делит остаток, а из 4 — нет."""
    members = {f"s{index}": {0: ((1080, 1140),)} for index in range(9)}

    plan = _plan(members, _params(min_members=3, max_members=4))

    assert len(plan.member_ids) == 3
    assert plan.full_week is True
    assert len(plan.remaining) == 6


def test_narrowest_members_win_equal_size():
    """При равном размере выбираются ученики с меньшей полезной шириной."""
    members = {
        "a": {0: ((1080, 1140),)},
        "b": {0: ((1080, 1140),)},
        "c": {0: ((1080, 1200),)},
        "d": {0: ((1080, 1200),)},
    }

    plan = _plan(members, _params(min_members=2, max_members=2))

    assert set(plan.member_ids) == {"a", "b"}


def test_heuristic_finds_group_above_full_search_limit():
    """13 пригодных — префиксная эвристика всё равно даёт полную группу."""
    members = {
        f"s{index:02d}": {0: ((1080, 1140),), 2: ((1080, 1140),)}
        for index in range(13)
    }

    plan = _plan(
        members,
        _params(min_members=2, max_members=3, lessons_per_week=2),
    )

    assert plan.full_week is True
    assert 2 <= len(plan.member_ids) <= 3
    assert not plan.terminal


def test_student_without_common_time_is_excluded():
    """Пригодный, но занятый в слотах группы ученик получает `no-common-time`."""
    members = {
        "a": {0: ((1080, 1140),)},
        "b": {0: ((1080, 1140),)},
        "c": {1: ((1080, 1140),)},
    }

    plan = _plan(members, _params(min_members=2, max_members=2))

    assert set(plan.member_ids) == {"a", "b"}
    assert [(item.student_id, item.reason) for item in plan.excluded] == [
        ("c", NO_COMMON_TIME)
    ]


def test_terminal_plan_without_any_slots():
    """Нет свободных окон ни у кого — терминальный план без состава."""
    plan = _plan({"a": {}, "b": {}}, _params())

    assert plan.terminal is True
    assert plan.member_ids == ()


def test_small_full_week_is_terminal_small_week():
    """Полная неделя есть только у подгруппы меньше минимума."""
    members = {
        "a": {0: ((1080, 1140),)},
        "b": {0: ((1080, 1140),)},
        "c": {1: ((1080, 1140),)},
    }

    plan = _plan(members, _params(min_members=3, max_members=3))

    assert plan.terminal is True
    assert plan.limit_reason == LIMIT_SMALL_WEEK
    assert plan.full_week is True
    assert len(plan.member_ids) == 2


def test_tiny_partial_preview_is_terminal():
    """Подгруппа меньше минимума набирает только частичные слоты."""
    members = {
        "a": {0: ((1080, 1140),)},
        "b": {1: ((1080, 1140),)},
        "c": {2: ((1080, 1140),)},
    }

    plan = _plan(
        members,
        _params(min_members=2, max_members=3, lessons_per_week=2),
    )

    assert plan.terminal is True
    assert plan.limit_reason == LIMIT_TINY
    assert plan.full_week is False
    assert len(plan.member_ids) == 1


# --------------------------------------------------------------------------
# Адаптер: пригодность и причины
# --------------------------------------------------------------------------


def _add_lessons(student_id, weekday, start_hour):
    """Ставит уроки на все даты дня недели в горизонте."""
    with SessionLocal() as db:
        student = db.get(Student, student_id)
        tutor = db.get(Tutor, student.tutor_id)
        days = horizon_days(today_local(tutor))
        for day in (day for day in days if day.weekday() == weekday):
            db.add(
                Lesson(
                    student_id=student_id,
                    type="individual",
                    starts_at=datetime.combine(
                        day, time(start_hour, 0), tzinfo=UTC
                    ),
                    duration_min=60,
                    status="planned",
                )
            )
        db.commit()


def test_adapter_reasons_follow_stage_order(owner):
    """Причины первых пяти стадий назначаются по порядку проверок."""
    no_intervals, too_short, outside_workday, unavailable, busy = _students(
        owner, 5
    )
    draft_id = _draft(
        owner,
        {
            no_intervals: (),
            too_short: ((0, 600, 630),),
            outside_workday: ((0, 240, 300),),
            unavailable: ((1, 1080, 1140),),
            busy: ((2, 1080, 1140),),
        },
    )
    with SessionLocal() as db:
        db.add(
            TutorUnavailability(
                tutor_id=owner, mode="weekday", reason="dayoff", weekday=1
            )
        )
        db.commit()
    _add_lessons(busy, weekday=2, start_hour=18)

    with SessionLocal() as db:
        snapshot = split_snapshot(db, db.get(ScheduleDraft, draft_id))

    reasons = {
        exclusion.student_id: exclusion.reason
        for exclusion in snapshot.excluded
    }
    assert reasons[no_intervals] == NO_INTERVALS
    assert reasons[too_short] == WINDOW_TOO_SHORT
    assert reasons[outside_workday] == NO_WORKDAY_WINDOW
    assert reasons[unavailable] == ALL_DATES_UNAVAILABLE
    assert reasons[busy] == ALL_WINDOWS_BUSY
    assert snapshot.eligible_ids == ()


def test_adapter_marks_busy_windows(owner):
    """Все свободные окна заняты уроками — причина `all-windows-busy`."""
    student = _students(owner, 1)[0]
    target = _students(owner, 1)[0]
    draft_id = _draft(owner, {student: ((0, 1080, 1140),)})
    _add_lessons(target, weekday=0, start_hour=18)

    with SessionLocal() as db:
        snapshot = split_snapshot(db, db.get(ScheduleDraft, draft_id))

    assert snapshot.eligible_ids == ()
    assert [(item.student_id, item.reason) for item in snapshot.excluded] == [
        (student, ALL_WINDOWS_BUSY)
    ]


def test_adapter_eligible_count_ignores_ineligible(owner):
    """Порог считается по пригодным: 21 пригодный + 2 без интервалов."""
    eligible = _students(owner, 21)
    ineligible = _students(owner, 2, prefix="БезИнтервалов")
    intervals = {student_id: ((0, 1080, 1140),) for student_id in eligible}
    intervals.update({student_id: () for student_id in ineligible})
    draft_id = _draft(owner, intervals)

    with SessionLocal() as db:
        snapshot = split_snapshot(db, db.get(ScheduleDraft, draft_id))

    assert len(snapshot.eligible_ids) == 21
    assert len(snapshot.eligible_ids) > MAX_ELIGIBLE
    assert snapshot.plan.terminal is True


# --------------------------------------------------------------------------
# HTTP: матрица состояний
# --------------------------------------------------------------------------


def test_state_below_min(owner, client):
    """Состав меньше минимума — отдельное сообщение без расчёта."""
    student = _students(owner, 1)[0]
    draft_id = _draft(
        owner, {student: ((0, 1080, 1140),)}, min_members=2
    )

    page = _windows(client, draft_id).text

    assert "В черновике меньше учеников, чем минимум группы (нужно 2)" in page
    assert "Создать занятия" not in page


def test_state_bad_workday(owner, client):
    """Битые границы рабочего дня — просьба проверить настройки."""
    student = _students(owner, 1)[0]
    draft_id = _draft(owner, {student: ((0, 1080, 1140),)})
    with SessionLocal() as db:
        save_settings(
            db, owner, {"workday_start": "23:00", "workday_end": "06:00"}
        )

    page = _windows(client, draft_id).text

    assert "Проверьте настройки рабочего дня: начало не раньше конца" in page


def test_state_no_intervals(owner, client):
    """Ученики без интервалов — просьба добавить доступность."""
    student = _students(owner, 1)[0]
    draft_id = _draft(owner, {student: ()})

    page = _windows(client, draft_id).text

    assert "Сначала добавьте интервалы доступности" in page


def test_state_too_many_eligible(owner, client):
    """21 пригодный ученик — предел авторазбиения и список учеников."""
    students = _students(owner, 21)
    draft_id = _draft(
        owner,
        {student: ((0, 1080, 1140),) for student in students},
        max_members=4,
    )

    page = _windows(client, draft_id).text

    assert "Слишком много учеников с подходящей доступностью: 21" in page
    assert "Авторазбиение поддерживает до 20" in page
    assert "Предлагаемая группа" not in page


def test_state_single_for_whole_composition(owner, client):
    """Одна группа решает задачу — блок разбиения не рисуется."""
    students = _students(owner, 2)
    draft_id = _draft(
        owner,
        {student: ((0, 1080, 1140),) for student in students},
        max_members=4,
    )

    page = _windows(client, draft_id).text

    assert "Пн, 18:00–19:00" in page
    assert "Предлагаемая группа" not in page
    assert "Создать занятия" in page


def test_state_single_partial_keeps_create_button(owner, client):
    """Неполный одиночный каталог: строки о неполноте есть, кнопки нет.

    Набор недели из одного окна не собрать, поэтому создание недоступно
    при любом числе флагов (D10).
    """
    student = _students(owner, 1)[0]
    draft_id = _draft(
        owner, {student: ((0, 1080, 1140),)}, lessons_per_week=2
    )

    page = _windows(client, draft_id).text

    assert "Найдено 1 из 2 занятий в неделю" in page
    assert "Создать занятия" not in page
    assert 'x-data="windowCatalog(2, false)"' in page


def test_state_split_shows_group_and_remaining(owner, client):
    """Состав больше максимума — подгруппа, охват, остаток и кнопка."""
    students = _students(owner, 3)
    draft_id = _draft(
        owner,
        {student: ((0, 1080, 1140),) for student in students},
        min_members=1,
        max_members=2,
    )

    page = _windows(client, draft_id).text

    assert "Предлагаемая группа" in page
    assert "Название: Группа Черновик разбиения (1)" in page
    assert "В эту группу могут ходить 2 из 3" in page
    assert "Остались на следующую группу: 1" in page
    member_ids, slots = _group_form(page)
    assert len(member_ids) == 2
    assert slots == ["0:1080"]
    assert "Создать занятия" in page


def test_state_split_partial_hints_about_max(owner, client):
    """Полной недели нет и состав больше максимума — только предпросмотр."""
    students = _students(owner, 3)
    draft_id = _draft(
        owner,
        {student: ((0, 1080, 1140),) for student in students},
        min_members=1,
        max_members=2,
        lessons_per_week=2,
    )

    page = _windows(client, draft_id).text

    assert "Предлагаемая группа" in page
    assert "В черновике больше учеников, чем максимум группы (2)" in page
    assert "Создать занятия" not in page


def test_state_split_limited_few(owner, client):
    """Пригодных меньше минимума — терминальный предпросмотр `few`."""
    with_intervals = _students(owner, 1)[0]
    without = _students(owner, 1, prefix="БезИнтервалов")[0]
    draft_id = _draft(
        owner,
        {with_intervals: ((0, 1080, 1140),), without: ()},
        min_members=2,
        max_members=3,
    )

    page = _windows(client, draft_id).text

    assert "Подходящих учеников меньше, чем минимум группы (нужно 2)" in page
    assert TERMINAL_HINT in page
    assert "Создать занятия" not in page


def test_state_split_limited_small_week(owner, client):
    """Полная неделя только у пары — терминальный `small-week` без кнопки."""
    students = _students(owner, 3)
    draft_id = _draft(
        owner,
        {
            students[0]: ((0, 1080, 1140),),
            students[1]: ((0, 1080, 1140),),
            students[2]: ((1, 1080, 1140),),
        },
        min_members=3,
        max_members=3,
    )

    page = _windows(client, draft_id).text

    # Jinja экранирует `<` в тексте: сравниваем по сути сообщения.
    assert "Полная неделя есть только у 2" in page
    assert "учеников" in page
    assert TERMINAL_HINT in page
    assert "Создать занятия" not in page


def test_state_split_limited_tiny(owner, client):
    """Ни одна группа нужного размера не набирает слотов — `tiny`."""
    students = _students(owner, 3)
    draft_id = _draft(
        owner,
        {
            students[0]: ((0, 1080, 1140),),
            students[1]: ((1, 1080, 1140),),
            students[2]: ((2, 1080, 1140),),
        },
        min_members=2,
        max_members=3,
        lessons_per_week=2,
    )

    page = _windows(client, draft_id).text

    assert "Ни одна группа нужного размера не набирает занятий" in page
    assert "подходящих 1" in page
    assert "Не вошли в группу:" in page
    assert "Создать занятия" not in page


def test_state_split_terminal_without_eligible(owner, client):
    """Интервалы есть, но окон нет ни у кого — терминальное сообщение."""
    students = _students(owner, 2)
    draft_id = _draft(
        owner,
        {student: ((0, 600, 630),) for student in students},
    )

    page = _windows(client, draft_id).text

    assert "остались 2 без подходящих окон" in page
    assert "окно короче длительности занятия" in page
    assert "Создать занятия" not in page


def test_empty_draft_done_message_once(owner, client):
    """`done=1` на пустом черновике — сообщение о завершении разбиения."""
    draft_id = _draft(owner, {})

    plain = _windows(client, draft_id).text
    done = _windows(client, draft_id, done="1").text

    assert "В черновике нет учеников" in plain
    assert "Все ученики распределены по группам" in done


def test_split_error_is_fixed_text(owner, client):
    """`split_error` — фиксированный текст, произвольный query не эхоится."""
    student = _students(owner, 1)[0]
    draft_id = _draft(owner, {student: ((0, 1080, 1140),)})

    page = _windows(client, draft_id, split_error="changed").text
    injected = _windows(
        client, draft_id, split_error="<script>alert(1)</script>"
    ).text

    assert SPLIT_ERROR in page
    assert SPLIT_ERROR in injected
    assert "<script>alert(1)</script>" not in injected


# --------------------------------------------------------------------------
# HTTP: создание подгруппы
# --------------------------------------------------------------------------


def _draft_with_three(owner, *, name="Осень"):
    """Черновик из трёх совместимых учеников с максимумом группы 2."""
    students = _students(owner, 3)
    draft_id = _draft(
        owner,
        {student: ((0, 1080, 1140),) for student in students},
        name=name,
        min_members=1,
        max_members=2,
    )
    return draft_id, students


def test_create_lessons_from_subgroup(owner, client):
    """Валидная подгруппа создаёт группу с номерным именем и ведёт на форму."""
    draft_id, _ = _draft_with_three(owner)
    page = _windows(client, draft_id).text
    member_ids, slots = _group_form(page)

    response = client.post(
        f"/tutor/schedules/{draft_id}/create-lessons",
        data=_form_data(
            [("member_ids", value) for value in member_ids]
            + [("slot", value) for value in slots]
        ),
        follow_redirects=False,
    )

    assert response.status_code == 303
    location = response.headers["location"]
    assert location.startswith("/tutor/lessons/new?")
    assert f"draft_id={draft_id}" in location
    assert "slot=0%3A1080" in location
    with SessionLocal() as db:
        group = db.query(Group).one()
        assert group.name == "Группа Осень (1)"
        members = {
            row.student_id
            for row in db.query(GroupMember).filter_by(group_id=group.id)
        }
    assert members == set(member_ids)


def test_repeated_subgroup_click_increments_name(owner, client):
    """Повторный клик создаёт вторую группу с суффиксом (2)."""
    draft_id, _ = _draft_with_three(owner)
    page = _windows(client, draft_id).text
    member_ids, slots = _group_form(page)

    for _ in range(2):
        client.post(
            f"/tutor/schedules/{draft_id}/create-lessons",
            data=_form_data(
                [("member_ids", value) for value in member_ids]
                + [("slot", value) for value in slots]
            ),
            follow_redirects=False,
        )

    with SessionLocal() as db:
        names = sorted(group.name for group in db.query(Group).all())
    assert names == ["Группа Осень (1)", "Группа Осень (2)"]


def test_stale_slots_return_to_draft_with_error(owner, client):
    """Слот, которого уже нет, не создаёт группу и возвращает в черновик."""
    draft_id, _ = _draft_with_three(owner)
    page = _windows(client, draft_id).text
    member_ids, _ = _group_form(page)

    response = client.post(
        f"/tutor/schedules/{draft_id}/create-lessons",
        data=_form_data(
            [("member_ids", value) for value in member_ids]
            + [("slot", "0:1140")]
        ),
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert response.headers["location"] == (
        f"/tutor/schedules/{draft_id}?run=1&split_error=changed"
    )
    assert _counts()["groups"] == 0


def test_structural_garbage_is_404(owner, client):
    """Смешение режимов, пустые/дублирующиеся id, битые слоты — 404."""
    draft_id, students = _draft_with_three(owner)
    url = f"/tutor/schedules/{draft_id}/create-lessons"
    cases = (
        [("member_ids", students[0]), ("weekday", "0"), ("slot", "0:1080")],
        [("member_ids", ""), ("slot", "0:1080")],
        [
            ("member_ids", students[0]),
            ("member_ids", students[0]),
            ("slot", "0:1080"),
        ],
        [("member_ids", students[0]), ("slot", "0-1080")],
        [
            ("member_ids", students[0]),
            ("slot", "0:1080"),
            ("start_min", "1080"),
        ],
        [
            ("member_ids", students[0]),
            ("slot", "0:1080"),
            ("slot", "0:1140"),
        ],
        [*(("member_ids", value) for value in students), ("slot", "0:1080")],
        [
            ("member_ids", "00000000-0000-0000-0000-000000000000"),
            ("slot", "0:1080"),
        ],
    )

    for data in cases:
        response = client.post(
            url, data=_form_data(data), follow_redirects=False
        )
        assert response.status_code == 404, data

    assert _counts()["groups"] == 0


def test_foreign_draft_subgroup_is_404(owner, stranger, client):
    """Чужой черновик в новом режиме — 404, группа не создаётся."""
    draft_id, students = _draft_with_three(owner)

    response = client.post(
        f"/tutor/schedules/{draft_id}/create-lessons",
        data=_form_data(
            [("member_ids", students[0]), ("slot", "0:1080")]
        ),
        follow_redirects=False,
    )

    assert response.status_code == 404
    assert _counts()["groups"] == 0


# --------------------------------------------------------------------------
# Интеграция: цикл из трёх групп и `max_members=1`
# --------------------------------------------------------------------------


def test_three_group_cycle_clears_only_subgroup(owner, client):
    """Полный цикл: две подгруппы и одиночный остаток, адресная очистка.

    Ученики разных дней не мешают друг другу: серия первой группы
    занимает понедельник, а вторая ищется по среде, третья — по пятнице.
    """
    students = _students(owner, 5)
    monday = students[:2]
    wednesday = students[2:4]
    friday = students[4:]
    intervals = {student: ((0, 1080, 1140),) for student in monday}
    intervals.update(
        {student: ((2, 1080, 1140),) for student in wednesday}
    )
    intervals.update({student: ((4, 1080, 1140),) for student in friday})
    draft_id = _draft(
        owner, intervals, name="Поток", min_members=1, max_members=2
    )

    # Итерация 1: подгруппа понедельника.
    page = _windows(client, draft_id).text
    member_ids, _ = _group_form(page)
    assert set(member_ids) == set(monday)
    location = _submit_window_form(client, draft_id, page).headers["location"]
    response = _save_series(client, location)
    assert response.status_code == 303
    assert response.headers["location"] == f"/tutor/schedules/{draft_id}?run=1"
    assert _draft_members(draft_id) == set(wednesday) | set(friday)

    # Итерация 2: подгруппа среды.
    page = _windows(client, draft_id).text
    member_ids, _ = _group_form(page)
    assert set(member_ids) == set(wednesday)
    location = _submit_window_form(client, draft_id, page).headers["location"]
    _save_series(client, location)
    assert _draft_members(draft_id) == set(friday)

    # Итерация 3: одиночный остаток — каталог всего состава без подгруппы.
    page = _windows(client, draft_id).text
    assert "Предлагаемая группа" not in page
    assert 'name="slot" value="4:1080"' in page
    location = _submit_window_form(client, draft_id, page).headers["location"]
    response = _save_series(client, location)
    assert response.status_code == 303
    assert response.headers["location"] == (
        f"/tutor/schedules/{draft_id}?run=1&done=1"
    )
    assert _draft_members(draft_id) == set()
    assert _counts()["groups"] == 3
    page = _windows(client, draft_id, done="1").text
    assert "Все ученики распределены по группам" in page


def test_max_members_one_creates_single_student_groups(owner, client):
    """`max_members=1` — каждая итерация создаёт группу из одного ученика."""
    students = _students(owner, 2)
    draft_id = _draft(
        owner,
        {
            students[0]: ((0, 1080, 1140),),
            students[1]: ((2, 1080, 1140),),
        },
        name="Индивидуально",
        min_members=1,
        max_members=1,
    )

    for _ in range(2):
        page = _windows(client, draft_id).text
        member_ids, _ = _group_form(page)
        assert len(member_ids) <= 1
        location = _submit_window_form(client, draft_id, page).headers["location"]
        response = _save_series(client, location)
        assert response.status_code == 303

    assert _draft_members(draft_id) == set()
    assert _counts()["groups"] == 2
    with SessionLocal() as db:
        assert db.query(GroupMember).count() == 2


# --------------------------------------------------------------------------
# Предзаполнение формы урока
# --------------------------------------------------------------------------


def _next_occurrence(weekday, hour=18):
    """Ближайший будущий день `weekday` с началом `hour` (как в сервисе)."""
    now = datetime.now()
    candidate = now.replace(hour=hour, minute=0, second=0, microsecond=0)
    candidate += timedelta(days=(weekday - candidate.weekday()) % 7)
    if candidate <= now:
        candidate += timedelta(weeks=1)
    return candidate


def test_prefill_two_slots_and_member_ids(owner, client):
    """Два слота дают оба окна, а дата старта — по самому раннему вхождению."""
    students = _students(owner, 2)
    draft_id = _draft(
        owner,
        {student: ((0, 1080, 1140), (2, 1080, 1140)) for student in students},
        lessons_per_week=2,
    )
    with SessionLocal() as db:
        group = Group(tutor_id=owner, name="Группа предзаполнения")
        db.add(group)
        db.flush()
        db.add(GroupMember(group_id=group.id, student_id=students[0]))
        db.commit()
        group_id = group.id

    page = client.get(
        "/tutor/lessons/new",
        params=[
            ("group_id", group_id),
            ("draft_id", draft_id),
            ("slot", "0:1080"),
            ("slot", "2:1080"),
            ("member_ids", students[0]),
        ],
    ).text

    config = _form_config(page)
    assert [slot["weekday"] for slot in config["slots"]] == [0, 2]
    assert _hidden_values(page, "member_ids") == [students[0]]
    starts_local = datetime.fromisoformat(_input_value(page, "lesson-starts-at"))
    expected = min(_next_occurrence(0), _next_occurrence(2))
    assert starts_local.date() == expected.date()


def test_broken_slot_cancels_prefill(owner, client):
    """Битый слот отменяет предзаполнение, страница открывается без него."""
    students = _students(owner, 1)
    draft_id = _draft(owner, {students[0]: ((0, 1080, 1140),)})

    page = client.get(
        "/tutor/lessons/new",
        params=[
            ("draft_id", draft_id),
            ("slot", "0:1080"),
            ("slot", "bad"),
            ("member_ids", students[0]),
        ],
    ).text

    assert 'name="draft_id"' not in page
    assert _hidden_values(page, "member_ids") == []


def test_foreign_member_ids_filtered_from_prefill(owner, client):
    """`member_ids` не из черновика не попадают в скрытые поля формы."""
    student = _students(owner, 1)[0]
    extra = _students(owner, 1, prefix="Лишний")[0]
    draft_id = _draft(owner, {student: ((0, 1080, 1140),)})
    with SessionLocal() as db:
        group = Group(tutor_id=owner, name="Группа фильтрации")
        db.add(group)
        db.flush()
        db.add(GroupMember(group_id=group.id, student_id=student))
        db.commit()
        group_id = group.id

    page = client.get(
        "/tutor/lessons/new",
        params=[
            ("group_id", group_id),
            ("draft_id", draft_id),
            ("slot", "0:1080"),
            ("member_ids", student),
            ("member_ids", extra),
        ],
    ).text

    assert _hidden_values(page, "member_ids") == [student]
