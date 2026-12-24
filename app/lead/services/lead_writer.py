"""Запись изменений заявки: создание, статус, комментарий и связь с учеником."""

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.lead.models.lead import LEAD_STATUSES, Lead


def create_lead(
    db: Session, form_id: str, fields: list[dict]
) -> Lead:
    """Создаёт новую заявку со снимком видимых полей."""
    lead = Lead(form_id=form_id, fields=fields, status="new")
    db.add(lead)
    db.commit()
    return lead


def change_status(db: Session, lead: Lead, status: str) -> list[str]:
    """Меняет статус заявки; значение вне закрытого списка отклоняется."""
    if status not in LEAD_STATUSES:
        return ["Неизвестный статус заявки."]
    lead.status = status
    db.commit()
    return []


def mark_processed(db: Session, lead: Lead) -> None:
    """Помечает заявку обработанной."""
    lead.status = "processed"
    db.commit()


def mark_new(db: Session, lead: Lead) -> None:
    """Возвращает заявку в новые, не трогая созданного ученика."""
    lead.status = "new"
    db.commit()


def save_comment(db: Session, lead: Lead, comment: str) -> None:
    """Сохраняет внутренний комментарий; пустое значение — «нет комментария»."""
    cleaned = (comment or "").strip()
    lead.comment = cleaned or None
    db.commit()


def attach_student(db: Session, lead_id: str, student_id: str) -> bool:
    """Атомарно связывает ученика с ещё свободной заявкой.

    Условный `UPDATE ... WHERE student_id IS NULL`: при параллельном
    сохранении одной заявки выигрывает ровно один запрос, проигравший
    получает `False` и должен откатить созданного ученика. Коммит делает
    вызывающий код — ученик, контакты и связь сохраняются одной транзакцией.
    """
    result = db.execute(
        update(Lead)
        .where(Lead.id == lead_id, Lead.student_id.is_(None))
        .values(student_id=student_id, status="processed")
        .execution_options(synchronize_session=False)
    )
    return result.rowcount == 1
