"""Состав черновика: добавление и удаление ученика.

Правило «кого предлагать» переиспользуется из модуля групп
(`addable_students`): только свои ученики со статусами new/active,
архивные не предлагаются. Повторное добавление уже состоящего ученика
даёт понятную ошибку формы, а не 500 от UNIQUE и не тихое игнорирование:
гонка вкладок и устаревший список пикера реальны.

Импорт из групп взял псевдоним: локальный `addable_options_json`
принимает черновик и сам вычисляет исключения, поэтому совпадение имён
с групповой функцией затеняло бы импорт (рекурсия вместо выборки).
"""

from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.group.services.members import (
    addable_options_json as group_addable_options_json,
)
from app.group.services.members import addable_students, student_full_name
from app.scheduling.models.schedule_draft import ScheduleDraft
from app.scheduling.models.schedule_draft_member import ScheduleDraftMember
from app.scheduling.services.drafts import member_student_ids
from app.student.models.student import Student

# Сообщение о повторе: одинаково для проверки перед вставкой и для
# перехваченной гонки (UNIQUE) — пользователь видит один и тот же текст.
DUPLICATE_MEMBER_ERROR = "Ученик уже в черновике."


def add_member(
    db: Session, draft_id: str, student_id: str
) -> tuple[ScheduleDraftMember | None, list[str]]:
    """Добавляет ученика в черновик; повтор — ошибка формы.

    Гонку двух вкладок ловит UNIQUE на паре: `IntegrityError` превращается
    в ту же ошибку формы, что и предварительная проверка.
    """
    if student_id in member_student_ids(db, draft_id):
        return None, [DUPLICATE_MEMBER_ERROR]

    member = ScheduleDraftMember(draft_id=draft_id, student_id=student_id)
    db.add(member)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return None, [DUPLICATE_MEMBER_ERROR]
    return member, []


def delete_member(db: Session, member: ScheduleDraftMember) -> None:
    """Убирает ученика из черновика; сама запись ученика не затрагивается."""
    db.delete(member)
    db.commit()


def clear_members(
    db: Session,
    draft: ScheduleDraft,
    student_ids: list[str] | tuple[str, ...] | None = None,
) -> None:
    """Удаляет участников черновика; без коммита (TOCRM-83, TOCRM-84).

    `student_ids=None` — весь состав (прежнее поведение); список — только
    указанные ученики. Пустой список — безопасный no-op, а не «удалить
    всё»: POST с пустым `member_ids` не должен очищать черновик.

    Коммит делает вызывающая сторона — одной транзакцией с сохранением
    серии урока: при ошибке откатываются обе операции. Интервалы
    участников уходят каскадом (FK `ON DELETE CASCADE`), сам черновик
    и его параметры остаются.
    """
    condition = [ScheduleDraftMember.draft_id == draft.id]
    if student_ids is not None:
        if not student_ids:
            return
        condition.append(ScheduleDraftMember.student_id.in_(list(student_ids)))
    db.execute(delete(ScheduleDraftMember).where(*condition))


def addable_options_json(db: Session, tutor_id: str, draft_id: str) -> str:
    """JSON вариантов пикера: свои активные/новые ученики без уже добавленных."""
    return group_addable_options_json(
        db, tutor_id, exclude_ids=member_student_ids(db, draft_id)
    )


def member_row(member: ScheduleDraftMember, student: Student) -> dict:
    """Строка состава для шаблона: id строки, id ученика, имя и класс."""
    return {
        "member_id": member.id,
        "student_id": student.id,
        "name": student_full_name(student),
        "grade": student.grade,
    }
