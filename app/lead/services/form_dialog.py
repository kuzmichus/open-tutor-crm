"""Контекст диалога создания и редактирования формы заявки.

Один шаблон `_form_dialog.html` на три случая: новая форма, правка
существующей и повторный показ после ошибки валидации. При ошибке
присланные значения перекрывают сохранённые, а у существующей формы
ссылка и iframe остаются доступными.
"""

from app.lead.models.lead_form import LEAD_FIELD_LABELS
from app.lead.services.fields import default_fields, normalize_fields
from app.lead.services.presentation import form_public_link


def dialog_fields(fields: list[dict] | None) -> list[dict]:
    """Семь строк диалога с подписью по умолчанию для placeholder."""
    normalized = normalize_fields(fields) if fields else default_fields()
    return [
        {**item, "default_label": LEAD_FIELD_LABELS[item["key"]]}
        for item in normalized
    ]


def form_dialog_context(
    base_url: str,
    *,
    form=None,
    fields: list[dict] | None = None,
    name: str | None = None,
    errors: list[str] | None = None,
) -> dict:
    """Контекст диалога формы для шаблона `_form_dialog.html`."""
    source_fields = fields if fields is not None else (
        form.fields if form is not None else None
    )
    if name is None:
        name = form.name if form is not None else ""
    return {
        "form": form,
        "form_name": name or "",
        "dialog_fields": dialog_fields(source_fields),
        "errors": errors or [],
        "action": (
            f"/tutor/leads/forms/{form.id}" if form is not None
            else "/tutor/leads/forms"
        ),
        "public_link": (
            form_public_link(base_url, form.id) if form is not None else None
        ),
    }
