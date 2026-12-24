"""Список форм репетитора с агрегатными счётчиками заявок.

Формы показываются в порядке создания, количества заявок считаются одним
агрегатным запросом `GROUP BY form_id` — без запроса на строку (design.md
D4). Формы не удаляются и не отключаются, поэтому выборка не фильтрует по
признаку активности.
"""

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.lead.models.lead import Lead
from app.lead.models.lead_form import LeadForm
from app.lead.services.presentation import form_public_link


def forms_with_links(rows: list[dict], base_url: str) -> list[dict]:
    """Дополняет строки форм абсолютной ссылкой и HTML-кодом iframe."""
    result: list[dict] = []
    for row in rows:
        link = form_public_link(base_url, row["form"].id)
        result.append({**row, "url": link["url"], "iframe": link["iframe"]})
    return result


def tutor_forms(db: Session, tutor_id: str) -> list[dict]:
    """Формы репетитора с числом всех и новых заявок."""
    forms = list(
        db.scalars(
            select(LeadForm)
            .where(LeadForm.tutor_id == tutor_id)
            .order_by(LeadForm.created_at.asc())
        ).all()
    )
    if not forms:
        return []

    counts = {
        form_id: (total or 0, new or 0)
        for form_id, total, new in db.execute(
            select(
                Lead.form_id,
                func.count(Lead.id),
                func.sum(case((Lead.status == "new", 1), else_=0)),
            )
            .where(Lead.form_id.in_([form.id for form in forms]))
            .group_by(Lead.form_id)
        ).all()
    }

    rows: list[dict] = []
    for form in forms:
        total, new = counts.get(form.id, (0, 0))
        rows.append(
            {
                "form": form,
                "total": total,
                "new": int(new or 0),
            }
        )
    return rows
