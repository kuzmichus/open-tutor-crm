# Tasks

## 1. Форма результата и чистый алгоритм

- [x] 1.1 `app/scheduling/services/planned_window.py`: frozen-dataclass
  `PlannedWindow(weekday, start_min, end_min, width_min)`.
- [x] 1.2 `app/scheduling/services/plan_windows.py`: группировка свободных
  окон по `weekday`, ширина дня по всем датам, допустимые начала на сетке
  15 минут, `k = min(N, M)`, полный перебор сочетаний.
- [x] 1.3 Ключ ранжирования: сумма ширин, круговые расстояния, раннее время,
  тай-брейк `(weekday, start_min)`; выдача упорядочена по `(weekday, start_min)`.

## 2. Адаптер БД

- [x] 2.1 `app/scheduling/services/availability.py`: `plan_windows(db, draft)`
  читает `Tutor`, настройки, интервалы черновика; горизонт — 28 дат со
  строго следующего понедельника в зоне педагога.
- [x] 2.2 Занятость: один `lessons_for_range` на горизонт, четыре
  `coverage_for_week`; дата из покрытия исключается целиком.
- [x] 2.3 Чистые помощники `merge_intervals`, `subtract_intervals`,
  `free_windows`, `busy_by_date`: обрезка рабочим днём, объединение,
  вычитание занятости с прижиманием к суткам; `db.no_autoflush` на чтениях.

## 3. Тесты и спецификация

- [x] 3.1 `tests/test_scheduling_plan_windows.py`: unit-тесты чистого
  алгоритма и интервальной арифметики.
- [x] 3.2 Интеграционные сценарии `(db, draft)` с фабриками: уроки,
  недоступности, снимок длительности, отсутствие записей в БД.
- [x] 3.3 Синхронизация `openspec/specs/scheduling/spec.md`; прогон
  `uv run pytest` и узкого ruff.
