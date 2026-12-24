"""Список заявок репетитора для вкладки «Заявки» и счётчика сайдбара.

Владелец заявки выводится через JOIN к `lead_forms` (своей колонки
`tutor_id` у заявки нет). Колонки «Имя» и «Телефон» берутся из снимка:
первое заполненное поле ученика, иначе родителя. Сортировка — новые сверху
по дате отправки, без пагинации (спека lead-management).
"""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.lead.models.lead import (
    LEAD_STATUSES,
    LEAD_STATUS_LABELS,
    Lead,
)
from app.lead.models.lead_form import LeadForm
from app.lead.services.fields import snapshot_value

DASH = "—"

# Ключи снимка для колонок списка: сначала ученик, затем родитель.
_NAME_KEYS = ("student_name", "parent_name")
_PHONE_KEYS = ("student_phone", "parent_phone")


def normalize_status(status: str | None) -> str:
    """Статус фильтра из адреса; неизвестное значение — «Новые»."""
    return status if status in LEAD_STATUSES else "new"


def _first_value(lead, keys: tuple[str, ...]) -> str:
    """Первое непустое значение среди ключей снимка."""
    for key in keys:
        value = snapshot_value(lead, key)
        if value:
            return value
    return ""


def _lead_row(lead: Lead, form_name: str) -> dict:
    """Строка таблицы заявок с готовыми значениями колонок."""
    name = _first_value(lead, _NAME_KEYS)
    phone = _first_value(lead, _PHONE_KEYS)
    note = (lead.comment or "").strip()
    return {
        "lead": lead,
        "form_name": form_name,
        "name": name or DASH,
        "phone": phone or DASH,
        "note": note or DASH,
        "status_label": LEAD_STATUS_LABELS.get(lead.status, lead.status),
    }


def tutor_leads(
    db: Session, tutor_id: str, status: str | None = "new"
) -> list[dict]:
    """Заявки репетитора выбранного статуса, новые сверху."""
    status = normalize_status(status)
    rows = db.execute(
        select(Lead, LeadForm.name)
        .join(LeadForm, LeadForm.id == Lead.form_id)
        .where(LeadForm.tutor_id == tutor_id, Lead.status == status)
        .order_by(Lead.created_at.desc())
    ).all()
    return [_lead_row(lead, form_name) for lead, form_name in rows]


def new_leads_count(db: Session, tutor_id: str) -> int:
    """Число необработанных заявок репетитора — счётчик сайдбара."""
    return (
        db.scalar(
            select(func.count())
            .select_from(Lead)
            .join(LeadForm, LeadForm.id == Lead.form_id)
            .where(LeadForm.tutor_id == tutor_id, Lead.status == "new")
        )
        or 0
    )
