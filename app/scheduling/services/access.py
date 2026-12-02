"""Доступ к черновику расписания и его строкам.

Черновик — корневая сущность репетитора (`tutor_id` своей колонкой),
поэтому выборка делегирует общему `get_owned_entity`. У участника и
интервала своей колонки `tutor_id` нет — владелец проверяется через
JOIN по черновику в том же `SELECT`. Чужая строка и несуществующая
неразличимы: 404, а не 403.

`require_tutor_id` ри-экспортируется из общего доступа, чтобы вьюхи
модуля не зависели от `app.common.access` напрямую (правило AGENTS.md).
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
from app.scheduling.models.schedule_draft import ScheduleDraft
from app.scheduling.models.schedule_draft_interval import ScheduleDraftInterval
from app.scheduling.models.schedule_draft_member import ScheduleDraftMember

__all__ = [
    "LOGIN_URL",
    "LoginRequired",
    "get_owned_interval",
    "get_owned_member",
    "get_owned_schedule_draft",
    "require_tutor_id",
]


def get_owned_schedule_draft(
    db: Session, draft_id: str, tutor_id: str
) -> ScheduleDraft:
    """Черновик этого репетитора либо 404."""
    return get_owned_entity(db, ScheduleDraft, draft_id, tutor_id)


def get_owned_member(
    db: Session, draft: ScheduleDraft, member_id: str
) -> ScheduleDraftMember:
    """Участник этого черновика либо 404.

    Владелец выводится из черновика, а не из колонки участника: строки
    другого черновика (в том числе чужого репетитора) неразличимы с
    несуществующими.
    """
    member = db.scalars(
        select(ScheduleDraftMember).where(
            ScheduleDraftMember.id == member_id,
            ScheduleDraftMember.draft_id == draft.id,
        )
    ).one_or_none()
    if member is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    return member


def get_owned_interval(
    db: Session, draft: ScheduleDraft, member_id: str, interval_id: str
) -> ScheduleDraftInterval:
    """Интервал участника этого черновика либо 404.

    Владелец выводится JOIN'ом интервал → участник → черновик: черновик
    уже проверен на репетитора, поэтому достаточно связки `interval_id +
    member_id + draft_id`. Интервал другого участника того же черновика,
    чужие и несуществующие id неразличимы: 404.
    """
    interval = db.scalars(
        select(ScheduleDraftInterval)
        .join(
            ScheduleDraftMember,
            ScheduleDraftMember.id == ScheduleDraftInterval.member_id,
        )
        .where(
            ScheduleDraftInterval.id == interval_id,
            ScheduleDraftMember.id == member_id,
            ScheduleDraftMember.draft_id == draft.id,
        )
    ).one_or_none()
    if interval is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    return interval
