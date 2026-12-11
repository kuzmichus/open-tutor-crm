# Tasks

## 1. Контекст и подпись

- [x] 1.1 `app/scheduling/services/plan_view.py`: `windows_context(db, draft,
  *, run=False)` — подсказка без вызова движка, различение пустых исходов,
  строка неполноты через `plural`.
- [x] 1.2 `app/scheduling/services/presentation.py`: `window_label` («Пн,
  18:00–19:00») и регистрация `schedule_window_label`.

## 2. Маршруты

- [x] 2.1 `app/scheduling/views/windows_partial.py`: `GET
  /tutor/schedules/{draft_id}/windows`, owned-access, `_windows.html`.
- [x] 2.2 Регистрация роутера в `views/__init__.py` до `/{draft_id}`.
- [x] 2.3 `draft_page.py`: разбор `run=1` и объединение контекста окон.

## 3. Разметка и сброс

- [x] 3.1 `_windows.html`: секция `.schedule-plan`, кнопка «Подобрать
  окна» с `search`, четыре состояния, горизонт, слоты.
- [x] 3.2 `draft.html`: контейнер `#draft-windows` с `hx-get` без `run` и
  триггерами `schedule-changed`/`schedule-saved`.
- [x] 3.3 `interval_create.py`, `interval_delete.py`: `HX-Trigger:
  schedule-changed` только в успешном htmx-ответе.

## 4. CSS

- [x] 4.1 Плоские правила `.schedule-plan`, `__head`, `__hint`, `__slots`,
  `__slot`, `__note` на токенах; пустые состояния — `.schedule-empty`.

## 5. Тесты и документация

- [x] 5.1 `tests/test_scheduling_plan_screen.py`: оба GET-пути, четыре
  состояния, горизонт, порядок слотов, неполный/полный набор.
- [x] 5.2 `tests/test_scheduling_crud.py`: событие `schedule-changed` при
  успехе и его отсутствие при ошибке.
- [x] 5.3 `tests/test_scheduling_isolation.py`: чужой и отсутствующий
  черновик — 404 на странице с `run` и на `/windows`.
- [x] 5.4 README, CHANGELOG, синхронизация `openspec/specs/scheduling`.
