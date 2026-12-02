"""Сервисы форм модуля scheduling: разбор без HTTP и правил БД.

`parse_draft_form` и `parse_interval_form` принимают dict: по правилу
AGENTS.md сервис не знает про FastAPI, поэтому формы проверяются
напрямую, без поднятия HTTP-клиента.
"""

from types import SimpleNamespace

from app.common.services.weekdays import WEEKDAY_LABELS
from app.scheduling.services.draft_form import (
    empty_draft_form,
    parse_draft_form,
    validate_draft_data,
)
from app.scheduling.services.intervals import parse_interval_form
from app.scheduling.services.presentation import (
    interval_label,
    members_label,
    params_label,
)


def test_parse_draft_form_valid():
    data, errors = parse_draft_form(
        {
            "name": "  Черновик  ",
            "min_members": "2",
            "max_members": "4",
            "duration_min": "60",
            "lessons_per_week": "3",
        }
    )
    assert errors == []
    assert data == {
        "name": "Черновик",  # пробелы обрезаны
        "min_members": 2,
        "max_members": 4,
        "duration_min": 60,
        "lessons_per_week": 3,
    }


def test_parse_draft_form_empty_fields_give_each_error():
    _, errors = parse_draft_form({})
    assert "Укажите название черновика." in errors
    assert "Укажите минимальный состав группы." in errors
    assert "Укажите максимальный состав группы." in errors
    assert "Выберите длительность занятия." in errors
    assert "Укажите число занятий в неделю." in errors


def test_parse_draft_form_garbage_number_single_error():
    """Мусор вместо числа — одно сообщение, без дубля «укажите…»."""
    _, errors = parse_draft_form(
        {
            "name": "Черновик",
            "min_members": "два",
            "max_members": "4",
            "duration_min": "60",
            "lessons_per_week": "2",
        }
    )
    assert "Минимальный состав — целое число." in errors
    assert "Укажите минимальный состав группы." not in errors


def test_parse_draft_form_bounds_and_order_errors():
    _, errors = parse_draft_form(
        {
            "name": "Черновик",
            "min_members": "0",
            "max_members": "11",
            "duration_min": "61",
            "lessons_per_week": "9",
        }
    )
    assert "Минимальный состав — от 1 до 10." in errors
    assert "Максимальный состав — от 1 до 10." in errors
    assert "Длительность занятия — из списка допустимых значений." in errors
    assert "Занятий в неделю — от 1 до 7." in errors


def test_parse_draft_form_min_above_max():
    _, errors = parse_draft_form(
        {
            "name": "Черновик",
            "min_members": "6",
            "max_members": "3",
            "duration_min": "60",
            "lessons_per_week": "2",
        }
    )
    assert "Минимальный состав не может быть больше максимального." in errors


def test_validate_draft_data_repeats_form_rules():
    """Правила валидации одинаковы для формы и для writer'а."""
    errors = validate_draft_data(
        {"name": "", "min_members": 0, "max_members": 11, "duration_min": 61,
         "lessons_per_week": 0}
    )
    assert len(errors) == 5


def test_empty_draft_form_snapshot_duration():
    """Форма создания предзаполняется снимком длительности профиля."""
    form = empty_draft_form(default_duration=90)
    assert form["duration_min"] == "90"
    assert form["min_members"] == "2"
    assert form["max_members"] == "4"
    assert form["lessons_per_week"] == "2"


# --------------------------------------------------------------------------
# Форма интервала
# --------------------------------------------------------------------------


def test_parse_interval_form_valid():
    data, errors = parse_interval_form(
        {"weekday": "3", "start": "16:05", "end": "17:35"}
    )
    assert errors == []
    assert data == {"weekday": 3, "start_min": 965, "end_min": 1055}


def test_parse_interval_form_missing_all_fields():
    data, errors = parse_interval_form({})
    assert "Выберите день недели." in errors
    assert "Укажите время начала." in errors
    assert "Укажите время окончания." in errors
    assert data == {"weekday": None, "start_min": None, "end_min": None}


def test_parse_interval_form_garbage_times():
    data, errors = parse_interval_form(
        {"weekday": "1", "start": "16:xx", "end": "25:00"}
    )
    assert "Укажите корректное время начала." in errors
    assert "Укажите корректное время окончания." in errors
    assert data["start_min"] is None
    assert data["end_min"] is None


def test_parse_interval_form_end_not_after_start():
    """Конец не позже начала — ошибка, включая равенство («через полночь»)."""
    _, errors = parse_interval_form(
        {"weekday": "1", "start": "18:00", "end": "16:00"}
    )
    assert "Время окончания должно быть позже времени начала." in errors

    _, equal = parse_interval_form(
        {"weekday": "1", "start": "18:00", "end": "18:00"}
    )
    assert "Время окончания должно быть позже времени начала." in equal


def test_parse_interval_form_bad_weekday():
    _, errors = parse_interval_form(
        {"weekday": "7", "start": "16:00", "end": "17:00"}
    )
    assert "Выберите день недели." in errors


# --------------------------------------------------------------------------
# Представление (подписи шаблонов)
# --------------------------------------------------------------------------


def test_params_label():
    draft_like = SimpleNamespace(
        duration_min=60, lessons_per_week=2, min_members=2, max_members=4
    )
    assert params_label(draft_like) == "60 мин · 2 р/нед · мин. 2–макс. 4"


def test_members_label_pluralizes():
    draft_like = SimpleNamespace(min_members=2, max_members=4)
    assert members_label(1, draft_like) == "1 ученик (мин. 2, макс. 4)"
    assert members_label(2, draft_like) == "2 ученика (мин. 2, макс. 4)"
    assert members_label(5, draft_like) == "5 учеников (мин. 2, макс. 4)"
    assert members_label(0, draft_like) == "0 учеников (мин. 2, макс. 4)"


def test_interval_label_uses_common_weekdays():
    interval_like = SimpleNamespace(weekday=5, start_min=600, end_min=675)
    assert interval_label(interval_like) == "Сб, 10:00–11:15"
    # Подписи дней — общий кортеж из app/common (0 — понедельник).
    assert WEEKDAY_LABELS[0] == "Пн"
    assert len(WEEKDAY_LABELS) == 7
