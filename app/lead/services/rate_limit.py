"""Ограничение частоты отправок публичной формы заявки (design.md D8).

Повторяет механизм броней: ключ — sha256 от идентификатора формы и
грубого отпечатка клиента (только адрес сокета, без User-Agent), окно
фиксированное, строки старше суток удаляются при каждом обращении.
Проверка лимита ничего не пишет, счётчик увеличивается только после
успешной валидации и создания заявки.
"""

import hashlib
from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.lead.models.lead_attempt import (
    LEAD_ATTEMPT_LIMIT,
    LEAD_ATTEMPT_RETENTION_HOURS,
    LEAD_ATTEMPT_WINDOW_MIN,
    LeadAttempt,
)
from app.tutor.services.clock import as_utc

# Подробности внутренней проверки не раскрываются (спека public-lead-form).
RATE_LIMITED_MESSAGE = (
    "Слишком много заявок подряд. Попробуйте через несколько минут."
)


def attempt_key(form_id: str, fingerprint: str) -> str:
    """Ключ счётчика: sha256 от «форма + отпечаток клиента»."""
    raw = f"{form_id}:{fingerprint}".encode()
    return hashlib.sha256(raw).hexdigest()


def _window_start(now: datetime) -> datetime:
    """Начало текущего фиксированного окна подсчёта в UTC."""
    now = as_utc(now)
    step = LEAD_ATTEMPT_WINDOW_MIN * 60
    epoch_seconds = int(now.timestamp())
    return datetime.fromtimestamp(
        epoch_seconds - epoch_seconds % step, tz=now.tzinfo
    )


def _purge_old(db: Session, now: datetime) -> None:
    """Удаляет счётчики старше срока хранения."""
    cutoff = as_utc(now) - timedelta(hours=LEAD_ATTEMPT_RETENTION_HOURS)
    deleted = db.execute(
        delete(LeadAttempt).where(LeadAttempt.window_start < cutoff)
    )
    if deleted.rowcount:
        db.commit()


def is_rate_limited(
    db: Session,
    form_id: str,
    fingerprint: str,
    *,
    now: datetime,
) -> bool:
    """Исчерпан ли лимит отправок по этой форме для этого клиента."""
    _purge_old(db, now)
    key = attempt_key(form_id, fingerprint)
    count = db.scalar(
        select(LeadAttempt.count).where(
            LeadAttempt.key == key,
            LeadAttempt.window_start == _window_start(now),
        )
    )
    return bool(count) and count >= LEAD_ATTEMPT_LIMIT


def register_attempt(
    db: Session,
    form_id: str,
    fingerprint: str,
    *,
    now: datetime,
) -> None:
    """Увеличивает счётчик отправок по форме после успешной заявки."""
    key = attempt_key(form_id, fingerprint)
    window_start = _window_start(now)

    row = db.scalars(
        select(LeadAttempt).where(
            LeadAttempt.key == key,
            LeadAttempt.window_start == window_start,
        )
    ).one_or_none()

    if row is not None:
        row.count += 1
        db.commit()
        return

    db.add(LeadAttempt(key=key, window_start=window_start, count=1))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = db.scalars(
            select(LeadAttempt).where(
                LeadAttempt.key == key,
                LeadAttempt.window_start == window_start,
            )
        ).one_or_none()
        if existing is not None:
            existing.count += 1
            db.commit()


def client_fingerprint(request) -> str:
    """Грубый отпечаток клиента: только адрес сокета, без User-Agent."""
    client = getattr(request, "client", None)
    host = getattr(client, "host", "") or ""
    return host
