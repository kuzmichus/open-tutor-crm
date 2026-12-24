"""Конфигурация полей формы заявки, валидация и снимок (design.md D2).

Чистый сервис без БД и HTTP: правила видимости, обязательности, снимка и
разбора публичной отправки тестируются отдельно и перепроверяются на
сервере при каждом POST.
"""

import re
from collections.abc import Mapping

from app.common.services.forms import text_value
from app.lead.models.lead_form import (
    LEAD_FIELD_KEYS,
    LEAD_FIELD_LABELS,
    LEAD_FORM_FIELD_DEFAULTS,
)

# Разумные ограничения значений публичной формы: защищают БД и карточку от
# гигантских строк, но не мешают обычным именам, телефонам и комментариям.
MAX_NAME_LEN = 200
MAX_PHONE_LEN = 64
MAX_EMAIL_LEN = 255
MAX_TEXT_LEN = 500

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def default_fields() -> list[dict]:
    """Конфигурация новой формы: все поля видимы, два обязательны."""
    return [dict(item) for item in LEAD_FORM_FIELD_DEFAULTS]


def effective_label(key: str, label: str | None) -> str:
    """Подпись поля: непустая настройка репетитора либо подпись из ТЗ."""
    cleaned = (label or "").strip()
    return cleaned or LEAD_FIELD_LABELS.get(key, key)


def _raw_entries(raw) -> dict[str, Mapping]:
    """Приводит список или словарь конфигурации к словарю по ключу поля."""
    entries: dict[str, Mapping] = {}
    if isinstance(raw, Mapping):
        for key, value in raw.items():
            if isinstance(value, Mapping):
                entries[str(key)] = value
        return entries
    if isinstance(raw, (list, tuple)):
        for item in raw:
            if isinstance(item, Mapping) and item.get("key") in LEAD_FIELD_KEYS:
                entries[str(item["key"])] = item
    return entries


def normalize_fields(raw) -> list[dict]:
    """Приводит конфигурацию к семи ключам в порядке ТЗ.

    Подписи очищаются от пробелов, у скрытого поля обязательность
    сбрасывается: скрытое поле не может быть обязательным.
    """
    entries = _raw_entries(raw)
    defaults = {item["key"]: item for item in LEAD_FORM_FIELD_DEFAULTS}
    result: list[dict] = []
    for key in LEAD_FIELD_KEYS:
        entry = entries.get(key, defaults[key])
        visible = bool(entry.get("visible", True))
        required = bool(entry.get("required", False)) if visible else False
        label = entry.get("label", "")
        label = label.strip() if isinstance(label, str) else ""
        result.append(
            {
                "key": key,
                "visible": visible,
                "label": label,
                "required": required,
            }
        )
    return result


def parse_fields_form(form) -> list[dict]:
    """Собирает конфигурацию полей из данных диалога формы.

    Поля названы `field_{key}_visible`, `field_{key}_label` и
    `field_{key}_required` — по одной тройке на каждое из семи полей.
    """
    from app.common.services.forms import checked

    items: list[dict] = []
    for key in LEAD_FIELD_KEYS:
        items.append(
            {
                "key": key,
                "visible": checked(form, f"field_{key}_visible"),
                "label": text_value(form, f"field_{key}_label"),
                "required": checked(form, f"field_{key}_required"),
            }
        )
    return normalize_fields(items)


def validate_config(fields: list[dict], name: str) -> list[str]:
    """Ошибки настроек формы: название, подписи, видимость, обязательность."""
    errors: list[str] = []
    cleaned_name = (name or "").strip()
    if not cleaned_name:
        errors.append("Укажите название формы.")
    elif len(cleaned_name) > 100:
        errors.append("Название формы — не длиннее 100 символов.")

    visible = [item for item in fields if item.get("visible")]
    if not visible:
        errors.append("Сделайте видимым хотя бы одно поле.")
    if not any(item.get("visible") and item.get("required") for item in fields):
        errors.append("Отметьте хотя бы одно обязательное поле.")

    for item in fields:
        label = (item.get("label") or "").strip()
        if len(label) > 100:
            errors.append(
                f"Подпись поля «{effective_label(item.get('key', ''), label)}» — "
                "не длиннее 100 символов."
            )
    return errors


def submission_values(fields_config: list[dict], form) -> dict[str, str]:
    """Введённые значения видимых полей — для повторного показа формы."""
    values: dict[str, str] = {}
    for item in fields_config:
        if not item.get("visible"):
            continue
        key = item["key"]
        values[key] = text_value(form, key)
    return values


def visible_fields(fields_config: list[dict]) -> list[dict]:
    """Видимые поля публичной формы в порядке ТЗ с подписями и типом ввода."""
    result: list[dict] = []
    for item in fields_config:
        if not item.get("visible"):
            continue
        key = item["key"]
        if key in ("student_phone", "parent_phone"):
            input_type, limit = "tel", MAX_PHONE_LEN
        elif key == "email":
            input_type, limit = "email", MAX_EMAIL_LEN
        elif key in ("student_name", "parent_name"):
            input_type, limit = "text", MAX_NAME_LEN
        else:
            input_type, limit = "text", MAX_TEXT_LEN
        result.append(
            {
                "key": key,
                "label": effective_label(key, item.get("label")),
                "required": bool(item.get("required")),
                "input_type": input_type,
                "maxlength": limit,
            }
        )
    return result


def parse_submission(
    fields_config: list[dict], form
) -> tuple[dict[str, str] | None, list[str]]:
    """Проверяет публичную отправку; возвращает значения или ошибки."""
    values = submission_values(fields_config, form)
    errors: list[str] = []

    for item in fields_config:
        if not item.get("visible"):
            continue
        key = item["key"]
        label = effective_label(key, item.get("label"))
        value = values.get(key, "")

        if item.get("required") and not value:
            errors.append(f"Заполните поле «{label}».")
            continue

        limit = MAX_TEXT_LEN
        if key in ("student_name", "parent_name"):
            limit = MAX_NAME_LEN
        elif key in ("student_phone", "parent_phone"):
            limit = MAX_PHONE_LEN
        elif key == "email":
            limit = MAX_EMAIL_LEN

        if len(value) > limit:
            errors.append(f"Поле «{label}» — не длиннее {limit} символов.")
            continue

        if key == "email" and value and not _EMAIL_RE.match(value):
            errors.append(f"Поле «{label}»: укажите корректный email.")

    if errors:
        return None, errors
    return values, []


def snapshot_fields(
    fields_config: list[dict],
    submitted: Mapping,
    form_labels: Mapping | None = None,
) -> list[dict]:
    """Снимок видимых полей заявки: подпись и обрезанное значение.

    Скрытые поля в снимок не попадают, даже если их значение пришло в
    запросе. Подпись фиксируется на момент отправки, поэтому последующее
    переименование поля в форме старую заявку не меняет.
    """
    snapshot: list[dict] = []
    for item in fields_config:
        if not item.get("visible"):
            continue
        key = item["key"]
        label_source = item.get("label")
        if form_labels and key in form_labels:
            label_source = form_labels.get(key)
        raw = submitted.get(key, "")
        value = raw.strip() if isinstance(raw, str) else ""
        snapshot.append(
            {
                "key": key,
                "label": effective_label(key, label_source),
                "value": value,
            }
        )
    return snapshot


def snapshot_value(lead, key: str) -> str:
    """Значение поля из снимка заявки; отсутствующее поле — пустая строка."""
    for item in lead.fields or []:
        if isinstance(item, Mapping) and item.get("key") == key:
            value = item.get("value")
            return value.strip() if isinstance(value, str) else ""
    return ""
