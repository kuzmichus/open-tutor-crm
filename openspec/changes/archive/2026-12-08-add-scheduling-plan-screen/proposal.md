# Proposal

## Why

Движок подбора окон (TOCRM-81) уже умеет по сохранённому черновику
возвращать детерминированный недельный набор слотов, но на странице
черновика результата не видно: репетитор не может запустить подбор и
сравнить варианты. Нужна секция «Предложенные окна», которая показывает
результат по явному действию и поясняет пустоту.

## What Changes

- Новая полноширинная секция «Предложенные окна» на странице
  `/tutor/schedules/{draft_id}` под панелями «Ученики» и «Интервалы».
- Кнопка «Подобрать окна» (иконка `search`) — всегда доступная ссылка:
  `?run=1` для полной страницы без JS и `hx-get` на партиал окон.
- Новый `GET /tutor/schedules/{draft_id}/windows`: без `run` — подсказка,
  с `?run=1` — результат (слоты, горизонт, строка неполноты) или один из
  двух пустых исходов.
- Сервис `app/scheduling/services/plan_view.py` собирает контекст партиала
  и вызывает `availability.plan_windows(db, draft)` только при запуске.
- Подпись слота «Пн, 18:00–19:00» — хелпер в
  `app/scheduling/services/presentation.py`.
- Новое событие `schedule-changed` в успешных ответах добавления и удаления
  интервала; секция сбрасывается в подсказку по `schedule-changed` и
  `schedule-saved` без пересчёта.
- CSS-префикс `schedule-plan` в `app/static/styles.css`.

**Вне области:**

- Создание группы и серии уроков из слота (TOCRM-83), авторазбиение
  (TOCRM-84), финализация и навигация (TOCRM-85).
- Изменение движка подбора, состава черновика, моделей и схемы БД.
- Пересчёт при изменении состава: движок состав не учитывает.

## Impact

- Новое: `app/scheduling/services/plan_view.py`,
  `app/scheduling/views/windows_partial.py`,
  `app/scheduling/templates/scheduling/_windows.html`,
  `tests/test_scheduling_plan_screen.py`,
  `openspec/changes/add-scheduling-plan-screen/`.
- Изменяется: `draft_page.py`, `draft.html`, `interval_create.py`,
  `interval_delete.py`, `presentation.py`, `views/__init__.py`,
  `app/static/styles.css`, `tests/test_scheduling_crud.py`,
  `tests/test_scheduling_isolation.py`, `README.md`, `CHANGELOG.md`.
- Схема БД, миграции, зависимости и конфигурация не меняются.
