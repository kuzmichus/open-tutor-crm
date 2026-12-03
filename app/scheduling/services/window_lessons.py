"""Создание группы из состава черновика (TOCRM-83).

Кнопка «Создать занятия» на предложенном окне: группа получает
автоимя «Группа <название черновика>» и весь состав черновика, остальные
поля — пустые/дефолтные (цена, описание, ссылка на встречу заполняются
потом в карточке группы). Фильтрации учеников по покрытию интервалами
нет, уникальности имени нет: повторные клики создают новые группы.

Сервис не знает про FastAPI: на вход — сессия, проверенный черновик и
id репетитора, на выход — группа или список ошибок штатной валидации
группы. Ошибки валидации не оставляют частично созданной группы:
`create_group` коммитит только после успешных проверок.
"""

from sqlalchemy.orm import Session

from app.group.models.group import Group, NAME_MAX_LENGTH
from app.group.services.group_writer import create_group
from app.scheduling.models.schedule_draft import ScheduleDraft
from app.scheduling.services.drafts import member_student_ids

# Префикс автоимени: «Группа <название черновика>».
GROUP_NAME_PREFIX = "Группа "


def draft_group_name(draft: ScheduleDraft) -> str:
    """Автоимя группы из названия черновика в пределах `NAME_MAX_LENGTH`.

    Название черновика само может быть до 100 символов, а префикс
    добавляет ещё 7 — без усечения штатная валидация группы отклоняла бы
    создание для любого черновика длиннее 93 символов (TOCRM-83).
    Усекаем название, сохраняя обязательный префикс.
    """
    name = f"{GROUP_NAME_PREFIX}{draft.name}"
    return name[:NAME_MAX_LENGTH]


def draft_group_data(db: Session, draft: ScheduleDraft) -> dict:
    """Данные для штатного `create_group` из параметров черновика.

    Имя черновика обязательно непустое (проверка формы черновика),
    поэтому префикс всегда даёт непустое название группы. Состав —
    все ученики черновика; поля формы группы имитируются минимально:
    `membership_submitted` и `member_ids` нужны writer'у, `joined` и
    `prices` пусты — даты вступления и индивидуальные цены дефолтные.
    """
    return {
        "name": draft_group_name(draft),
        "description": None,
        "price": None,
        "meeting_url": None,
        "meeting_url_submitted": True,
        "notes": None,
        "notes_submitted": True,
        "membership_submitted": True,
        "member_ids": member_student_ids(db, draft.id),
        "removed_ids": [],
        "joined": {},
        "prices": {},
    }


def create_group_from_draft(
    db: Session, draft: ScheduleDraft, tutor_id: str
) -> tuple[Group | None, list[str]]:
    """Создаёт группу со всем составом черновика; ошибки — как у формы группы.

    Пустой состав — ошибка валидации: группа без участников из окна
    не создаётся, черновик остаётся как был.
    """
    return create_group(db, tutor_id, draft_group_data(db, draft))
