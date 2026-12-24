"""Сборка роутера модуля lead (по одному эндпоинту на файл).

Статические маршруты (`/tutor/leads`, `/list`, `/count`, `/forms/new`,
`/forms`) регистрируются до параметрических `/{lead_id}` и `/{form_id}`,
иначе параметрический путь перехватил бы их (AGENTS.md, п. 3).
Публичная форма `/f/...` с остальными путями не пересекается.
"""

from fastapi import APIRouter

from app.lead.views import (
    count,
    form_dialog,
    form_save,
    forms_partial,
    lead_actions,
    lead_card,
    leads_list,
    page,
    public_form,
)

router = APIRouter()

# Статические пути — первыми.
router.include_router(page.router)  # GET /tutor/leads
router.include_router(leads_list.router)  # GET /tutor/leads/list
router.include_router(count.router)  # GET /tutor/leads/count
router.include_router(forms_partial.router)  # GET /tutor/leads/forms
router.include_router(form_dialog.router)  # GET /tutor/leads/forms/new, .../edit
router.include_router(form_save.router)  # POST /tutor/leads/forms, .../{id}
# Затем действия по id заявки.
router.include_router(lead_card.router)  # GET /tutor/leads/{lead_id}
router.include_router(lead_actions.router)  # POST /tutor/leads/{lead_id}/...
# Публичная поверхность.
router.include_router(public_form.router)  # GET/POST /f/{form_id}
