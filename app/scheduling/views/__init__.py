"""Модуль «Составление расписания»: список черновиков и карточка.

Маршруты:

- `GET /tutor/schedules` — список карточек;
- `GET /tutor/schedules/list` — партиал сетки для htmx;
- `GET /tutor/schedules/new` — модалка создания;
- `POST /tutor/schedules` — создание черновика;
- `GET /tutor/schedules/{draft_id}` — страница черновика;
- `GET /tutor/schedules/{draft_id}/edit` — модалка редактирования;
- `POST /tutor/schedules/{draft_id}` — сохранение полей;
- `GET /tutor/schedules/{draft_id}/header` — партиал шапки;
- `POST /tutor/schedules/{draft_id}/delete` — удаление;
- `GET /tutor/schedules/{draft_id}/members` — партиал состава;
- `POST /tutor/schedules/{draft_id}/members` — добавление ученика;
- `POST /tutor/schedules/{draft_id}/members/{member_id}/delete`;
- `GET .../members/{member_id}/intervals` — партиал интервалов участника;
- `POST .../members/{member_id}/intervals` — добавление интервала участнику;
- `POST .../members/{member_id}/intervals/{interval_id}/delete`;
- `GET /tutor/schedules/{draft_id}/windows` — партиал предложенных окон;
- `POST /tutor/schedules/{draft_id}/create-lessons` — создание группы
  из состава черновика по выбранному окну (TOCRM-83).

Статические пути (`/list`, `/new`) подключаются до `/{draft_id}`, иначе
параметрический маршрут перехватил бы их (правило AGENTS.md).
"""

from fastapi import APIRouter

from app.scheduling.views import (
    create_draft,
    create_window_lessons,
    delete_draft,
    draft_header,
    draft_page,
    edit_draft,
    index,
    interval_create,
    interval_delete,
    interval_panel,
    list_partial,
    member_create,
    member_delete,
    member_panel,
    new_draft,
    update_draft,
    windows_partial,
)

router = APIRouter()
router.include_router(index.router)
router.include_router(list_partial.router)
# Статические пути — до маршрутов с `{draft_id}`.
router.include_router(new_draft.router)
router.include_router(create_draft.router)
# Карточка и вложенные действия черновика.
router.include_router(draft_page.router)
router.include_router(edit_draft.router)
router.include_router(update_draft.router)
router.include_router(draft_header.router)
router.include_router(delete_draft.router)
router.include_router(member_panel.router)
router.include_router(member_create.router)
router.include_router(member_delete.router)
router.include_router(interval_panel.router)
router.include_router(interval_create.router)
router.include_router(interval_delete.router)
router.include_router(windows_partial.router)
router.include_router(create_window_lessons.router)
