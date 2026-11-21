"""Retention репетитора: удаление истёкших сессий и ключей восстановления.

Строки сессий (`tutor_sessions`) и одноразовых ключей сброса
(`tutor_password_reset_tokens`) живут ограниченное время, но раньше ничего
их не удаляло: таблицы росли без ограничения, а протухший ключ оставался
в БД (аудит run-1, low). Задание cron `tutor.retention` удаляет:

- истёкшие сессии репетитора;
- ключи сброса — истёкшие и уже использованные.

Без коммита: коммит делает runner cron (`app/common/services/cron.py`).
Отбор по «сейчас» — задание идемпотентно: наложение прогонов и повторный
запуск безопасны.
"""

from sqlalchemy import delete, or_
from sqlalchemy.orm import Session

from app.tutor.models.password_reset_token import PasswordResetToken
from app.tutor.models.tutor_session import TutorSession
from app.tutor.services.clock import utcnow


def cleanup_expired(db: Session) -> int:
    """Удаляет истёкшие сессии и погашенные/истёкшие ключи; возвращает число строк."""
    now = utcnow()
    sessions = db.execute(
        delete(TutorSession).where(TutorSession.expires_at <= now)
    )
    tokens = db.execute(
        delete(PasswordResetToken).where(
            or_(
                PasswordResetToken.expires_at <= now,
                PasswordResetToken.used_at.is_not(None),
            )
        )
    )
    return sessions.rowcount + tokens.rowcount
