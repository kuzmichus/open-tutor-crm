"""Создание и обновление формы заявки (design.md D2, D7).

Сервис не знает про FastAPI: проверяет название и конфигурацию полей,
нормализует её и сохраняет. Удаления и отключения формы нет: форма всегда
доступна по своей ссылке, пока существует.
"""

from sqlalchemy.orm import Session

from app.lead.models.lead_form import LeadForm
from app.lead.services.fields import normalize_fields, validate_config


def create_form(
    db: Session, tutor_id: str, name: str, fields: list[dict]
) -> tuple[LeadForm | None, list[str]]:
    """Создаёт форму; при ошибках возвращает список сообщений."""
    name = (name or "").strip()
    normalized = normalize_fields(fields)
    errors = validate_config(normalized, name)
    if errors:
        return None, errors

    form = LeadForm(tutor_id=tutor_id, name=name, fields=normalized)
    db.add(form)
    db.commit()
    return form, []


def update_form(
    db: Session, form: LeadForm, name: str, fields: list[dict]
) -> tuple[LeadForm | None, list[str]]:
    """Обновляет форму; чужая форма сюда не попадает (проверяет доступ)."""
    name = (name or "").strip()
    normalized = normalize_fields(fields)
    errors = validate_config(normalized, name)
    if errors:
        return None, errors

    form.name = name
    form.fields = normalized
    db.commit()
    return form, []
