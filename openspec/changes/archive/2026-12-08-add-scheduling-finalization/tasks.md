# Tasks

## 1. Навигация

- [x] 1.1 `sidebar.html`: подпись «Составление расписания», иконка
  `calendar-cog`, перенос в группу к «Урокам», `schedules` в перечне
  `active_page`.
- [x] 1.2 Пересобрать `app/static/icons.js` (`calendar-cog` добавлен,
  `calendar-days` сохранён).

## 2. Быстрое удаление пустого черновика

- [x] 2.1 `members_panel_context`: признак пустого состава из готовых строк.
- [x] 2.2 `_members.html`: блок `.schedule-empty-draft` с текстом и формой
  `POST .../delete` со скрытым `expect_empty=1`.
- [x] 2.3 `styles.css`: правила `.schedule-empty-draft`,
  `.schedule-empty-draft__text`, `.schedule-empty-draft__action`.

## 3. Защита от устаревшей вкладки

- [x] 3.1 `delete_draft(db, draft, *, require_empty=False) -> list[str]`,
  проверка состава в транзакции удаления.
- [x] 3.2 Вьюха: чтение формы, guard до `is_htmx`, 303 на `?stale_delete=1`.
- [x] 3.3 `STALE_DELETE_MESSAGE`, приём `stale_delete` в `draft_page`,
  вывод `.error` с `role="alert"` в `draft.html`.

## 4. Тесты и смоук

- [x] 4.1 `tests/test_scheduling_finalization.py`: показ блока, удаление
  пустого, отказ при непустом составе, 404 чужому репетитору.
- [x] 4.2 `tests/test_scheduling_pages.py`: подпись, иконка, активный пункт,
  порядок меню, новые ожидания пустого состояния.
- [x] 4.3 `scripts/smoke_demo.py`: `/tutor/schedules` в `PAGES`.

## 5. Документация и проверки

- [x] 5.1 README и CHANGELOG (`TOCRM-85`).
- [x] 5.2 Синхронизировать дельты в `openspec/specs/`.
- [x] 5.3 `pytest`, `smoke_demo`, узкий `ruff`, `alembic check`.