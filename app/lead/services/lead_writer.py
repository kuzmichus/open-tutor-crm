"""Запись изменений заявки: создание, статус, комментарий и связь с учеником."""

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


def attach_student(db: Session, lead: Lead, student_id: str) -> None:
    """Связывает заявку с созданным учеником и помечает её обработанной."""
    lead.student_id = student_id
    lead.status = "processed"
    db.commit()
