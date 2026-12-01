"""Запись черновика расписания: создание, обновление, удаление.

Сохранение атомарно: либо применяются все поля, либо ничего. Проверки
формы повторяются здесь (как в `group_writer`): форма могла прийти в
обход разбора.

`duration_min` при создании подставляется снимком из настроек профиля
(`default_lesson_duration`), но в самой форме поле редактируемое —
черновик хранит своё значение и от изменений профиля не зависит.
"""

from sqlalchemy.orm import Session

from app.scheduling.models.schedule_draft import ScheduleDraft
from app.scheduling.services.draft_form import validate_draft_data
from app.tutor.services.settings import default_lesson_duration


def create_draft(
    db: Session, tutor_id: str, data: dict
) -> tuple[ScheduleDraft | None, list[str]]:
    """Создаёт черновик; при ошибке ничего не сохраняет."""
    errors = validate_draft_data(data)
    if errors:
        db.rollback()
        return None, errors

    draft = ScheduleDraft(
        tutor_id=tutor_id,
        name=data["name"],
        min_members=data["min_members"],
        max_members=data["max_members"],
        duration_min=data["duration_min"],
        lessons_per_week=data["lessons_per_week"],
    )
    db.add(draft)
    db.commit()
    return draft, []


def update_draft(db: Session, draft: ScheduleDraft, data: dict) -> list[str]:
    """Обновляет все поля черновика; при ошибке откатывает изменения."""
    errors = validate_draft_data(data)
    if errors:
        db.rollback()
        return errors

    draft.name = data["name"]
    draft.min_members = data["min_members"]
    draft.max_members = data["max_members"]
    draft.duration_min = data["duration_min"]
    draft.lessons_per_week = data["lessons_per_week"]
    db.commit()
    return []


def delete_draft(db: Session, draft: ScheduleDraft) -> None:
    """Удаляет черновик: состав и интервалы уходят каскадом."""
    db.delete(draft)
    db.commit()


def default_duration(db: Session, tutor_id: str) -> int:
    """Снимок длительности из настроек профиля для формы создания."""
    return default_lesson_duration(db, tutor_id)
