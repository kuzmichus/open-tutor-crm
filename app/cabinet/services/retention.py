"""Retention кабинетов: удаление истёкших сессий учеников и контактов.

Сессии кабинетов (`StudentSession`, `ContactSession`) истекают через
7 дней, но раньше их строки не удалялись никогда — таблицы росли с каждым
входом (аудит run-1, low). Задание cron `cabinet.retention` удаляет
истёкшие строки обоих типов. Без коммита: коммит делает runner cron.
Отбор по «сейчас» — задание идемпотентно.

Приглашения не чистятся: у ученика/контакта одна строка приглашения
(перевыпуск переиспользует её), роста нет.
"""

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.cabinet.models.contact_session import ContactSession
from app.cabinet.models.session import StudentSession
from app.tutor.services.clock import utcnow


def cleanup_expired(db: Session) -> int:
    """Удаляет истёкшие сессии учеников и контактов; возвращает число строк."""
    now = utcnow()
    students = db.execute(
        delete(StudentSession).where(StudentSession.expires_at <= now)
    )
    contacts = db.execute(
        delete(ContactSession).where(ContactSession.expires_at <= now)
    )
    return students.rowcount + contacts.rowcount
