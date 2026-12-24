"""Представление заявок и форм: подписи, даты, ссылка и iframe.

Чистые функции без БД и HTTP (шаблон не форматирует бизнес-данные сам,
AGENTS.md). Подписи статусов берутся из модели — один источник истины.
"""

from html import escape

from app.common.services.tutor_time import to_local
from app.lead.models.lead import LEAD_STATUS_LABELS, Lead
from app.lead.models.lead_form import LEAD_FIELD_KEYS, LEAD_FIELD_LABELS
from app.lead.services.fields import effective_label

DASH = "—"


def lead_status_label(status: str) -> str:
    """Подпись статуса заявки; неизвестное значение — как есть."""
    return LEAD_STATUS_LABELS.get(status or "", status or "")


def lead_sent_at(lead: Lead, tutor) -> str:
    """Дата и время отправки заявки в зоне педагога."""
    local = to_local(lead.created_at, tutor)
    return local.strftime("%d.%m.%Y, %H:%M")


def lead_value(value: str | None) -> str:
    """Значение для таблицы/карточки; пустое — прочерк."""
    cleaned = (value or "").strip()
    return cleaned or DASH


def form_path(form_id: str) -> str:
    """Относительный публичный адрес формы."""
    return f"/f/{form_id}"


def absolute_form_url(base_url: str, form_id: str) -> str:
    """Абсолютный публичный URL формы от текущего origin."""
    return f"{base_url.rstrip('/')}{form_path(form_id)}"


def iframe_code(url: str) -> str:
    """HTML-код вставки формы через iframe (без автоизменения высоты)."""
    return (
        f'<iframe src="{url}" width="100%" height="700" '
        'frameborder="0"></iframe>'
    )


def form_public_link(base_url: str, form_id: str) -> dict:
    """Ссылка и HTML-код iframe для диалога и строки таблицы форм."""
    url = absolute_form_url(base_url, form_id)
    return {"url": url, "iframe": iframe_code(url)}


def label_for(key: str, label: str | None) -> str:
    """Подпись поля формы для отображения."""
    return effective_label(key, label)


def register_template_helpers() -> None:
    """Регистрирует функции представления заявок в Jinja-окружении."""
    from app.templating import templates

    templates.env.globals.update(
        lead_status_label=lead_status_label,
        lead_sent_at=lead_sent_at,
        lead_value=lead_value,
        lead_field_keys=LEAD_FIELD_KEYS,
        lead_field_labels=LEAD_FIELD_LABELS,
        lead_form_url=absolute_form_url,
        lead_iframe_code=iframe_code,
        lead_label_for=label_for,
    )
