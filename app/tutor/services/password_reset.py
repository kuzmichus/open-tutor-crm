"""Одноразовые ключи восстановления пароля репетитора.

Ключ (`tutor_password_reset_tokens`) создаётся по запросу со страницы
восстановления и живёт ограниченное время. Использованный или истёкший
ключ отклоняется; повторная установка пароля по нему невозможна.
"""

import secrets
from datetime import timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.tutor.models.password_reset_token import PasswordResetToken
from app.tutor.services.clock import as_utc, utcnow

TOKEN_BYTES = 32
TTL = timedelta(hours=24)

# Анонимная форма создания ключей не ограничивалась: каждый POST вставлял
# строку и (при SMTP) отправлял письмо (аудит run-1, low). Потолок активных
# ключей на аккаунт ограничивает и рост таблицы, и навязчивую рассылку.
MAX_PENDING_PER_TUTOR = 5


class PasswordResetService:
    """Создание, проверка и погашение ключей восстановления пароля."""

    def create(self, db: Session, tutor_id: str) -> str | None:
        """Создаёт ключ и возвращает его значение для ссылки.

        Активных (не использованных и не истёкших) ключей у аккаунта не
        может быть больше `MAX_PENDING_PER_TUTOR`: при достижении потолка
        новый не создаётся, вьюха отвечает тем же нейтральным текстом.
        `None` — лимит достигнут.
        """
        pending = db.scalar(
            select(func.count()).select_from(PasswordResetToken).where(
                PasswordResetToken.tutor_id == tutor_id,
                PasswordResetToken.used_at.is_(None),
                PasswordResetToken.expires_at > utcnow(),
            )
        )
        if pending >= MAX_PENDING_PER_TUTOR:
            return None
        token = PasswordResetToken(
            tutor_id=tutor_id,
            token=secrets.token_urlsafe(TOKEN_BYTES),
            expires_at=utcnow() + TTL,
        )
        db.add(token)
        db.commit()
        return token.token

    def get_tutor_id(self, db: Session, token: str | None) -> str | None:
        """id репетитора по действующему ключу; иначе None.

        Действующий = существует, не использован и не истёк.
        """
        if not token:
            return None
        row = db.scalars(
            select(PasswordResetToken).where(PasswordResetToken.token == token)
        ).one_or_none()
        if row is None:
            return None
        if row.used_at is not None:
            return None
        if as_utc(row.expires_at) <= utcnow():
            return None
        return row.tutor_id

    def consume(self, db: Session, token: str) -> bool:
        """Гасит ключ в одной транзакции со сменой пароля; True — погашен.

        Погашение атомарное («только если ещё не погашен»): гонка двух
        одновременных сбросов по одному ключу сменяет пароль не более
        одного раза — проигравшая транзакция откатывается вьюхой и
        показывает недействительную ссылку (аудит run-1, low).
        """
        result = db.execute(
            update(PasswordResetToken)
            .where(
                PasswordResetToken.token == token,
                PasswordResetToken.used_at.is_(None),
            )
            .values(used_at=utcnow())
        )
        return result.rowcount == 1
