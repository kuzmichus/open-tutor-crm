"""Доступ к формам и заявкам репетитора.

`require_tutor_id` ри-экспортируется из общего модуля (AGENTS.md): вьюхи
модуля не зависят от `common` напрямую. У заявки нет своей колонки
`tutor_id` — владелец выводится через JOIN к форме, поэтому выборка одна
на проверку доступа. Чужая и несуществующая запись неразличимы: 404.
"""

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.common.access import (
    LOGIN_URL,
    LoginRequired,
    get_owned_entity,
    require_tutor_id,
)
from app.lead.models.lead import Lead
from app.lead.models.lead_form import LeadForm

__all__ = [
    "LOGIN_URL",
    "LoginRequired",
    "get_owned_form",
    "get_owned_lead",
    "require_tutor_id",
]


def get_owned_form(db: Session, form_id: str, tutor_id: str) -> LeadForm:
    """Форма этого репетитора либо 404."""
    return get_owned_entity(db, LeadForm, form_id, tutor_id)


def get_owned_lead(db: Session, lead_id: str, tutor_id: str) -> Lead:
    """Заявка этого репетитора (владелец формы) либо 404."""
    lead = db.scalars(
        select(Lead)
        .join(LeadForm, LeadForm.id == Lead.form_id)
        .where(Lead.id == lead_id, LeadForm.tutor_id == tutor_id)
    ).one_or_none()
    if lead is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    return lead
