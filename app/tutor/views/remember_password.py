"""Восстановление пароля: запрос ссылки по email.

Два режима, и выбирает их конфигурация сервера:

- **почта настроена** (`SMTP_HOST`) — на email репетитора уходит письмо со
  ссылкой сброса, а страница показывает нейтральное подтверждение. Одинаковый
  текст для существующего и неизвестного email не раскрывает, есть ли аккаунт;
- **почта не настроена** — восстановление недоступно: страница сообщает, что
  отправка почты на сервере не настроена, а ссылка пишется в лог приложения,
  откуда её может взять владелец сервера.

Ссылка не показывается на странице ни в одном режиме: иначе любой, кто знает
чужой email, мог бы сбросить пароль, просто открыв форму.
"""

import logging

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.mail.services.sender import email_enabled
from app.templating import templates
from app.tutor.models.tutor import Tutor
from app.tutor.services.password_reset import PasswordResetService
from app.tutor.services.password_reset_email import send_password_reset_email
from app.tutor.services.registration_mode import registration_open
from app.tutor.services.validation import is_valid_email

logger = logging.getLogger("mail")

router = APIRouter()

_reset = PasswordResetService()

# Нейтральное подтверждение: одинаково для существующего и неизвестного
# email, иначе форма превратилась бы в проверку «зарегистрирован ли».
_NEUTRAL_SENT = (
    "Если аккаунт с таким email существует, "
    "письмо со ссылкой для сброса пароля отправлено."
)
# Сообщение зависит от конфигурации сервера, а не от наличия аккаунта:
# одинаковый текст для любого email существование аккаунта не раскрывает.
_MAIL_OFF = (
    "Отправка почты на сервере не настроена, поэтому восстановление пароля "
    "недоступно. Обратитесь к администратору сервиса."
)


def _render(request: Request, db: Session, error: str | None, message: str | None):
    return templates.TemplateResponse(
        request,
        "tutor/remember_password.html",
        {
            "error": error,
            "message": message,
            # Закрытая регистрация (сингл-режим после первого запуска) —
            # ссылка на неё вела бы в 404, поэтому её не показываем (D5).
            "show_register": registration_open(db),
        },
    )


def _reset_url(token: str) -> str:
    """Ссылка на страницу нового пароля.

    Домен ссылки — только конфигурация (`APP_BASE_URL`): Host запроса
    контролирует отправитель, и ссылка в письме не должна указывать на его
    сайт (аудит run-1, medium). Без конфигурации возвращаем путь без домена
    — получатель письма не уводится на домен из заголовка запроса, а владелец
    видит в логе подсказку настроить `APP_BASE_URL`.
    """
    path = f"/tutor/reset-password?key={token}"
    base = settings.app_base_url.strip()
    if base:
        return base.rstrip("/") + path
    logger.warning(
        "APP_BASE_URL не задан: ссылка сброса отправлена без домена — %s. "
        "Задайте APP_BASE_URL, чтобы ссылки писем были кликабельными.",
        path,
    )
    return path


@router.get("/tutor/remember-password", response_class=HTMLResponse)
def remember_password_form(
    request: Request,
    db: Session = Depends(get_db),
) -> HTMLResponse:
    """Страница с полем ввода email."""
    return _render(request, db, error=None, message=None)


@router.post("/tutor/remember-password", response_class=HTMLResponse)
def remember_password_submit(
    request: Request,
    email: str = Form(""),
    db: Session = Depends(get_db),
) -> HTMLResponse:
    """Создаёт ключ и отправляет ссылку; для неизвестного email — заглушка."""
    email_clean = email.strip()
    if not email_clean or not is_valid_email(email_clean):
        return _render(
            request, db, error="Укажите корректный email.", message=None
        )

    with_mail = email_enabled()
    tutor = db.scalars(select(Tutor).where(Tutor.email == email_clean)).one_or_none()
    if tutor is None:
        # Нейтральное подтверждение: не раскрываем, существует ли аккаунт.
        return _render(
            request,
            db,
            error=None,
            message=_NEUTRAL_SENT if with_mail else _MAIL_OFF,
        )

    token = _reset.create(db, tutor.id)
    if token is None:
        # Лимит активных ключей достигнут: новый не создаём и письмо не
        # шлём — навязчивая рассылка владельцу невозможна (аудит run-1).
        # Ответ тот же нейтральный: ограничение не раскрывает аккаунт.
        if not with_mail:
            logger.warning(
                "Достигнут лимит активных ключей восстановления для %s", email_clean
            )
        return _render(request, db, error=None, message=_NEUTRAL_SENT if with_mail else _MAIL_OFF)

    link = _reset_url(token)

    if not with_mail:
        # Ссылка не показывается в браузере: её забирает владелец сервера из
        # логов. Без почты восстановление остаётся возможным только так.
        logger.warning(
            "Почта не настроена: ссылка восстановления пароля для %s — %s",
            email_clean,
            link,
        )
        return _render(request, db, error=None, message=_MAIL_OFF)

    errors = send_password_reset_email(
        to_email=tutor.email,
        tutor_name=tutor.name,
        reset_url=link,
    )
    if errors:
        # Сбой доставки виден в логах сервера, но не пользователю: сообщение
        # об ошибке раскрыло бы, что аккаунт с таким email существует.
        logger.warning(
            "Письмо восстановления пароля не отправлено (%s): %s",
            email_clean,
            "; ".join(errors),
        )
    return _render(request, db, error=None, message=_NEUTRAL_SENT)
