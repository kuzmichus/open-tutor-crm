"""Предзаполнение формы ученика из заявки (design.md D6).

Значения берутся из снимка полей заявки и внутреннего комментария.
Контакт родителя добавляется одной строкой в форму ученика: преподаватель
может отредактировать её до сохранения, а `Contact` создаётся вместе с
учеником в той же операции (`create_student`).
"""

from app.lead.services.fields import snapshot_value
from app.student.services.presentation import empty_student_form

# Подписи строк заметок: фиксированный порядок из ТЗ.
MESSENGER_PREFIX = "Предпочитаемый мессенджер"
CALL_TIME_PREFIX = "Удобное время для созвона"
COMMENT_PREFIX = "Комментарий"


def prefill_form(lead) -> dict:
    """Поля формы ученика, предзаполненные из заявки."""
    form = empty_student_form()
    student_name = snapshot_value(lead, "student_name")
    parent_name = snapshot_value(lead, "parent_name")
    form["first_name"] = student_name or parent_name
    form["phone"] = snapshot_value(lead, "student_phone")
    form["email"] = snapshot_value(lead, "email")

    lines: list[str] = []
    messenger = snapshot_value(lead, "messenger")
    call_time = snapshot_value(lead, "call_time")
    comment = (lead.comment or "").strip()
    if messenger:
        lines.append(f"{MESSENGER_PREFIX}: {messenger}")
    if call_time:
        lines.append(f"{CALL_TIME_PREFIX}: {call_time}")
    if comment:
        lines.append(f"{COMMENT_PREFIX}: {comment}")
    form["notes"] = "\n".join(lines)
    return form


def prefill_contact_rows(lead) -> list[dict]:
    """Строка контакта родителя из полей заявки (если они заполнены)."""
    parent_name = snapshot_value(lead, "parent_name")
    parent_phone = snapshot_value(lead, "parent_phone")
    if not (parent_name or parent_phone):
        return []
    return [
        {
            "contact_id": "",
            "full_name": parent_name or "Родитель",
            "phone": parent_phone,
            "email": "",
            "relation": "родитель",
            "remind_lesson": False,
            "remind_homework": False,
            "remind_cancel": False,
        }
    ]


def lead_prefill(lead) -> tuple[dict, list[dict]]:
    """Возвращает `(значения формы, строки контактов)` из заявки."""
    return prefill_form(lead), prefill_contact_rows(lead)
