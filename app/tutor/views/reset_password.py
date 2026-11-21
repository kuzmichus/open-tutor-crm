"""Установка нового пароля по ключу восстановления."""

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.templating import templates
from app.tutor.models.tutor import Tutor
from app.tutor.services.password_hasher import PasswordHasher
from app.tutor.services.password_reset import PasswordResetService
from app.tutor.services.sessions import SessionService

router = APIRouter()

_reset = PasswordResetService()
_sessions = SessionService()
_hasher = PasswordHasher()

INVALID_LINK = "Ссылка недействительна или устарела. Запросите новую."


def _render(request: Request, key: str, error: str | None, show_form: bool):
    return templates.TemplateResponse(
        request,
        "tutor/reset_password.html",
        {"key": key, "error": error, "show_form": show_form},
    )


def _show_invalid(request: Request, key: str) -> HTMLResponse:
    return _render(request, key, error=INVALID_LINK, show_form=False)


@router.get("/tutor/reset-password", response_class=HTMLResponse)
def reset_password_form(
    request: Request,
    db: Session = Depends(get_db),
) -> HTMLResponse:
    """Форма нового пароля; по недействующему ключу — сообщение об ошибке."""
    key = request.query_params.get("key", "")
    if _reset.get_tutor_id(db, key) is None:
        return _show_invalid(request, key)
    return _render(request, key, error=None, show_form=True)


@router.post("/tutor/reset-password", response_class=HTMLResponse)
def reset_password_submit(
    request: Request,
    key: str = Form(""),
    password: str = Form(""),
    password_confirm: str = Form(""),
    db: Session = Depends(get_db),
):
    """Меняет пароль и погашает ключ.

    Новый пароль применяется только парой с совпадающим повтором — так же,
    как при регистрации и в настройках безопасности. Пустой пароль или
    несовпадение — ошибка без смены и без гашения ключа.
    """
    tutor_id = _reset.get_tutor_id(db, key)
    if tutor_id is None:
        return _show_invalid(request, key)

    if not password:
        return _render(request, key, error="Укажите новый пароль.", show_form=True)

    if password != password_confirm:
        return _render(request, key, error="Пароли не совпадают.", show_form=True)

    tutor = db.get(Tutor, tutor_id)
    if tutor is None:
        return _show_invalid(request, key)

    tutor.password_hash = _hasher.hash(password)
    # Ключ гасится атомарно («только если ещё не погашен»): гонка двух
    # сбросов по одному ключу сменяет пароль не более одного раза, вторая
    # транзакция откатывается (аудит run-1, low).
    if not _reset.consume(db, key):
        db.rollback()
        return _show_invalid(request, key)
    # Ротация пароля завершает все действующие сессии (OWASP ASVS 3.3.3):
    # та же транзакция, что и новый hash (аудит run-1, medium).
    _sessions.revoke_all(db, tutor_id)
    db.commit()

    return RedirectResponse(url="/tutor/login?reset=1", status_code=303)
