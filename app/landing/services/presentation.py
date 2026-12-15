"""Форматирование данных лендинга для шаблонов.

Чистые функции без диска и HTTP: дата создания лендинга показывается в
формате `ДД.ММ.ГГГГ`, пустая дата главного лендинга — прочерком.
"""

from datetime import datetime


def format_landing_date(value: datetime | None) -> str:
    """Дата создания в формате `ДД.ММ.ГГГГ`; `None` — прочерк «—»."""
    if value is None:
        return "—"
    return value.strftime("%d.%m.%Y")


def register_template_helpers() -> None:
    """Регистрирует фильтр даты лендинга в общем Jinja-окружении."""
    from app.templating import templates

    templates.env.filters["landing_date"] = format_landing_date
