"""Создание группы из состава черновика (TOCRM-83, TOCRM-84).

Кнопка «Создать занятия» создаёт группу из всего состава (старый режим)
или из выбранной подгруппы авторазбиения. Остальные поля — пустые/
дефолтные (цена, описание, ссылка на встречу заполняются потом в
карточке группы). Фильтрации учеников по покрытию интервалами нет,
уникальности имени нет: повторные клики создают новые группы.

Сервис не знает про FastAPI: на вход — сессия, проверенный черновик и
id репетитора, на выход — группа или список ошибок штатной валидации
группы. Ошибки валидации не оставляют частично созданной группы:
`create_group` коммитит только после успешных проверок.
"""

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.group.models.group import Group, NAME_MAX_LENGTH
from app.group.services.group_writer import create_group
from app.scheduling.models.schedule_draft import ScheduleDraft
from app.scheduling.services.drafts import member_student_ids

logger = logging.getLogger(__name__)

# Префикс автоимени: «Группа <название черновика>».
GROUP_NAME_PREFIX = "Группа "

# Резерв под номерной суффикс « (999)»: 6 символов.
_NUMBER_SUFFIX_RESERVE = len(" (999)")
_BASE_NAME_LIMIT = NAME_MAX_LENGTH - len(GROUP_NAME_PREFIX) - _NUMBER_SUFFIX_RESERVE
_MAX_NUMBER = 999


def draft_group_name(draft: ScheduleDraft) -> str:
    """Автоимя группы из названия черновика в пределах `NAME_MAX_LENGTH`.

    Название черновика само может быть до 100 символов, а префикс
    добавляет ещё 7 — без усечения штатная валидация группы отклоняла бы
    создание для любого черновика длиннее 93 символов (TOCRM-83).
    Усекаем название, сохраняя обязательный префикс.
    """
    name = f"{GROUP_NAME_PREFIX}{draft.name}"
    return name[:NAME_MAX_LENGTH]


def _number_suffixes(names: list[str], base: str) -> list[int]:
    """Существующие номера в именах «<база> (N)»; разбор в Python.

    SQL `LIKE` не нужен: групп у репетитора немного, а точное сравнение
    префикса и целого числа в скобках исключает ложные совпадения.
    """
    prefix = f"{base} ("
    numbers: list[int] = []
    for name in names:
        if not (name.startswith(prefix) and name.endswith(")")):
            continue
        middle = name[len(prefix) : -1]
        if middle.isdigit():
            numbers.append(int(middle))
    return numbers


def next_group_name(db: Session, draft: ScheduleDraft) -> str:
    """Будущее имя группы из подгруппы: «Группа X (N)».

    Номер — максимум существующего суффикса плюс один. При переполнении
    (N > 999) суффикс не добавляется: имя остаётся базовым, в лог уходит
    предупреждение. Гонка двух вкладок может дать два одинаковых номера —
    имена групп не уникальны по ТЗ.
    """
    base = f"{GROUP_NAME_PREFIX}{draft.name[:_BASE_NAME_LIMIT]}"
    names = list(
        db.scalars(
            select(Group.name).where(Group.tutor_id == draft.tutor_id)
        ).all()
    )
    number = max(_number_suffixes(names, base), default=0) + 1
    if number > _MAX_NUMBER:
        logger.warning(
            "Автоимя группы превысило предел номера: %s (N=%s)",
            base,
            number,
        )
        return base
    return f"{base} ({number})"


def draft_group_data(
    db: Session,
    draft: ScheduleDraft,
    *,
    student_ids: list[str] | None = None,
    name: str | None = None,
) -> dict:
    """Данные для штатного `create_group` из параметров черновика.

    `student_ids=None` — весь состав (прежнее поведение); список — только
    выбранная подгруппа. Имя черновика обязательно непустое (проверка
    формы черновика), поэтому префикс всегда даёт непустое название.
    """
    return {
        "name": name or draft_group_name(draft),
        "description": None,
        "price": None,
        "meeting_url": None,
        "meeting_url_submitted": True,
        "notes": None,
        "notes_submitted": True,
        "membership_submitted": True,
        "member_ids": (
            member_student_ids(db, draft.id)
            if student_ids is None
            else list(student_ids)
        ),
        "removed_ids": [],
        "joined": {},
        "prices": {},
    }


def create_group_from_draft(
    db: Session,
    draft: ScheduleDraft,
    tutor_id: str,
    *,
    student_ids: list[str] | None = None,
    name: str | None = None,
) -> tuple[Group | None, list[str]]:
    """Создаёт группу из состава или подгруппы черновика.

    Без аргументов — прежнее поведение: весь состав и имя «Группа X».
    Пустой состав — ошибка валидации: группа без участников не создаётся,
    черновик остаётся как был.
    """
    return create_group(
        db,
        tutor_id,
        draft_group_data(db, draft, student_ids=student_ids, name=name),
    )
