"""Тесты чистого сервиса полей формы заявки."""

from app.lead.models.lead_form import (
    LEAD_FIELD_KEYS,
    LEAD_FIELD_LABELS,
)
from app.lead.services.fields import (
    MAX_NAME_LEN,
    default_fields,
    effective_label,
    normalize_fields,
    parse_fields_form,
    parse_submission,
    snapshot_fields,
    snapshot_value,
    submission_values,
    validate_config,
    visible_fields,
)


def test_default_fields_all_visible_and_student_required():
    """Новая форма: все поля видимы, обязательны имя и телефон ученика."""
    fields = default_fields()
    assert [item["key"] for item in fields] == list(LEAD_FIELD_KEYS)
    assert all(item["visible"] for item in fields)
    required = [item["key"] for item in fields if item["required"]]
    assert required == ["student_name", "student_phone"]


def test_normalize_fields_restores_order_and_defaults():
    """Неполная конфигурация дополняется семью полями в порядке ТЗ."""
    fields = normalize_fields([{"key": "email", "visible": False, "label": "  Почта  "}])
    assert [item["key"] for item in fields] == list(LEAD_FIELD_KEYS)
    email = next(item for item in fields if item["key"] == "email")
    assert email == {"key": "email", "visible": False, "label": "Почта", "required": False}


def test_hidden_field_required_is_reset():
    """У скрытого поля обязательность сбрасывается и на сервере."""
    fields = normalize_fields(
        [{"key": "student_name", "visible": False, "required": True, "label": ""}]
    )
    student_name = next(item for item in fields if item["key"] == "student_name")
    assert student_name["visible"] is False
    assert student_name["required"] is False


def test_effective_label_falls_back_to_default():
    """Пустая подпись заменяется подписью из ТЗ."""
    assert effective_label("student_name", "  ") == LEAD_FIELD_LABELS["student_name"]
    assert effective_label("student_name", "Имя ребёнка") == "Имя ребёнка"


def test_validate_config_reports_errors():
    """Проверяются название, видимость, обязательность и длина подписи."""
    fields = default_fields()
    assert validate_config(fields, "Форма") == []

    no_name = validate_config(fields, "   ")
    assert "Укажите название формы." in no_name

    too_long_name = validate_config(fields, "я" * 101)
    assert any("не длиннее 100" in error for error in too_long_name)

    all_hidden = [
        {**item, "visible": False, "required": False} for item in fields
    ]
    errors = validate_config(all_hidden, "Форма")
    assert "Сделайте видимым хотя бы одно поле." in errors
    assert "Отметьте хотя бы одно обязательное поле." in errors

    no_required = [{**item, "required": False} for item in fields]
    assert "Отметьте хотя бы одно обязательное поле." in validate_config(
        no_required, "Форма"
    )

    long_label = [{**item, "label": "я" * 101} for item in fields]
    assert any(
        "не длиннее 100" in error for error in validate_config(long_label, "Форма")
    )


def test_parse_fields_form_collects_three_values_per_key():
    """Поля диалога читаются по именам `field_<key>_visible/label/required`."""
    form = {
        "field_student_name_visible": "on",
        "field_student_name_label": "Имя ребёнка",
        "field_student_name_required": "on",
        "field_parent_name_visible": "on",
        "field_parent_name_label": "",
        "field_parent_name_required": "on",
    }
    fields = parse_fields_form(form)
    by_key = {item["key"]: item for item in fields}
    assert by_key["student_name"]["label"] == "Имя ребёнка"
    assert by_key["student_name"]["required"] is True
    # Скрытые по умолчанию поля: обязательность сброшена, подпись пустая.
    assert by_key["parent_name"]["visible"] is True
    assert by_key["parent_name"]["required"] is True
    assert by_key["parent_name"]["label"] == ""
    assert by_key["email"]["visible"] is False
    assert by_key["email"]["required"] is False


def test_visible_fields_order_labels_and_input_types():
    """Публичная форма получает только видимые поля с типами ввода."""
    fields = normalize_fields(
        [
            {"key": "student_name", "visible": True, "required": True, "label": "Имя"},
            {"key": "parent_name", "visible": False, "required": False, "label": ""},
            {"key": "student_phone", "visible": True, "required": True, "label": ""},
            {"key": "parent_phone", "visible": False, "required": False, "label": ""},
            {"key": "email", "visible": True, "required": False, "label": "Почта"},
            {"key": "call_time", "visible": False, "required": False, "label": ""},
            {"key": "messenger", "visible": True, "required": False, "label": ""},
        ]
    )
    visible = visible_fields(fields)
    assert [item["key"] for item in visible] == [
        "student_name",
        "student_phone",
        "email",
        "messenger",
    ]
    assert visible[0]["label"] == "Имя"
    assert visible[0]["input_type"] == "text"
    assert visible[1]["input_type"] == "tel"
    assert visible[1]["label"] == LEAD_FIELD_LABELS["student_phone"]
    assert visible[2]["input_type"] == "email"
    assert visible[3]["input_type"] == "text"


def test_parse_submission_requires_visible_fields_and_valid_email():
    """Обязательность, limit длины и email проверяются на сервере."""
    fields = default_fields()
    values, errors = parse_submission(fields, {"student_phone": "+7 999"})
    assert "Заполните поле «Имя ученика»." in errors
    assert values is None

    values, errors = parse_submission(
        fields,
        {"student_name": "Маша", "student_phone": "+7 999", "email": "не-email"},
    )
    assert any("корректный email" in error for error in errors)
    assert values is None

    values, errors = parse_submission(
        fields, {"student_name": "я" * (MAX_NAME_LEN + 1), "student_phone": "+7"}
    )
    assert any(str(MAX_NAME_LEN) in error for error in errors)

    values, errors = parse_submission(
        fields, {"student_name": "Маша", "student_phone": "+7 999"}
    )
    assert errors == []
    assert values == {
        "student_name": "Маша",
        "parent_name": "",
        "student_phone": "+7 999",
        "parent_phone": "",
        "email": "",
        "call_time": "",
        "messenger": "",
    }


def test_parse_submission_ignores_hidden_fields():
    """Скрытое обязательное поле не проверяется и в значения не попадает."""
    fields = normalize_fields(
        [
            {"key": key, "visible": key == "email", "required": key == "email", "label": ""}
            for key in LEAD_FIELD_KEYS
        ]
    )
    values, errors = parse_submission(
        fields,
        {"student_name": "Скрытое", "email": "a@b.ru"},
    )
    assert errors == []
    assert "student_name" not in values


def test_snapshot_fields_fixes_labels_and_skips_hidden():
    """В снимок попадают только видимые поля с подписью на момент отправки."""
    fields = normalize_fields(
        [
            {
                "key": key,
                "visible": key in ("student_name", "email"),
                "required": key == "student_name",
                "label": {
                    "student_name": "Имя ребёнка",
                    "parent_name": "Имя родителя",
                }.get(key, ""),
            }
            for key in LEAD_FIELD_KEYS
        ]
    )
    snapshot = snapshot_fields(
        fields,
        {"student_name": "  Маша  ", "parent_name": "Скрытое", "email": "a@b.ru"},
        form_labels={"student_name": "Имя"},
    )
    assert snapshot == [
        {"key": "student_name", "label": "Имя", "value": "Маша"},
        {"key": "email", "label": LEAD_FIELD_LABELS["email"], "value": "a@b.ru"},
    ]
    assert snapshot_value(
        type("Lead", (), {"fields": snapshot})(), "student_name"
    ) == "Маша"
    assert snapshot_value(
        type("Lead", (), {"fields": snapshot})(), "parent_name"
    ) == ""
