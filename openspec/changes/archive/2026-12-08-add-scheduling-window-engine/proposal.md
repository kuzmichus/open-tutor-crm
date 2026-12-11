# Proposal

## Why

Черновик расписания (TOCRM-80) уже хранит интервалы доступности, длительность
и число занятий в неделю, но сам подбор окон остаётся ручным: репетитор
перебирает варианты в голове. Нужен детерминированный движок, который по
сохранённому черновику предлагает один лучший недельный набор окон для будущей
серии уроков.

## What Changes

- Новый чистый сервис `app/scheduling/services/plan_windows.py`: функция
  `plan_windows(free_by_date, duration_min, lessons_per_week)` без БД и HTTP —
  полный перебор сочетаний дней недели, четыре критерия ранжирования,
  частичный и пустой результат.
- `app/scheduling/services/availability.py`: публичный адаптер
  `plan_windows(db, draft)` — читает черновик, настройки рабочего дня, уроки
  репетитора и отметки недоступности и собирает свободные окна 28 дат
  горизонта.
- `app/scheduling/services/planned_window.py`: frozen-dataclass
  `PlannedWindow(weekday, start_min, end_min, width_min)` — форма результата.
- Движок ничего не пишет в БД, не знает про HTTP и не фильтрует по составу
  черновика.

**Вне области:**

- Экран режима планирования (TOCRM-82), создание группы и серии из
  предложенного слота (TOCRM-83), авторазбиение (TOCRM-84).
- Учёт занятости участников в других группах, окон для записи и броней:
  v1 считает только занятость репетитора.
- Различение причин пустого результата: экран TOCRM-82 поясняет пустоту сам.

## Impact

- Новое: `app/scheduling/services/planned_window.py`,
  `app/scheduling/services/plan_windows.py`,
  `app/scheduling/services/availability.py`,
  `tests/test_scheduling_plan_windows.py`,
  `openspec/changes/add-scheduling-window-engine/`.
- Изменяется: `openspec/specs/scheduling/spec.md` (требования движка).
- Схема БД, существующий CRUD черновиков, шаблоны, роуты, README и CHANGELOG
  не меняются.
