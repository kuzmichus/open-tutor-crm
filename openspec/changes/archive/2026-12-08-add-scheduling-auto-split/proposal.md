# Proposal

## Why

Секция «Предложенные окна» уже подбирает один недельный набор по всему
составу черновика (TOCRM-81/82) и создаёт из него группу с серией уроков
(TOCRM-83). Если учеников больше `max_members`, план пуст или неполон,
одна группа задачу не решает: репетитору приходится вручную угадывать,
кого объединить и какие окна предложить.

## What Changes

- Итеративное авторазбиение: одна явно запущенная итерация (`?run=1`)
  предлагает одну подгруппу, полная сохранённая серия удаляет только её
  участников, следующий запуск считает следующую группу. Число групп не
  ограничено.
- Новый чистый движок `plan_next_group` с типами `SplitParams`,
  `SplitPlan`, `SplitExclusion`; существующий `plan_windows`
  переиспользуется без изменений.
- Адаптер `split_data.py`: один проход по БД, пригодность учеников,
  причины исключения, полезная и шаблонная ширина, вызов движка.
- Новые состояния секции: `empty-draft`, `below-min`, `bad-workday`,
  `too-many`, `single`, `single-partial`, `split`, `split-partial`,
  `split-limited`, `split-terminal`; подписи и причины — в
  `presentation.py`.
- POST `create-lessons` принимает подгруппу (`member_ids` + повторяющиеся
  `slot`), пересчитывает и сверяет её план, создаёт группу с номерным
  именем; старый режим без `member_ids` сохранён.
- Форма урока принимает несколько слотов и `member_ids`, дата старта
  считается по всем слотам; очистка состава адресная и атомарная.
- После сохранения серии — возврат в черновик с `run=1`, `done=1` только
  при опустевшем составе.

**Вне области:**

- Изменения схемы БД и миграции.
- Изменение чистого движка `plan_windows`.
- Автоматическое создание групп и уроков без действия пользователя.
- Отмена/пересборка уже созданных групп.

## Impact

- Новое: `app/scheduling/services/split_params.py`,
  `split_exclusion.py`, `split_plan.py`, `plan_next_group.py`,
  `split_data.py`,
  `tests/test_scheduling_auto_split.py`,
  `openspec/changes/add-scheduling-auto-split/`.
- Изменяется: `plan_view.py`, `presentation.py`, `window_lessons.py`,
  `members.py`, `create_window_lessons.py`, `draft_page.py`,
  `windows_partial.py`, `_windows.html`, `styles.css`,
  `app/lesson/views/create.py`, `schedule_prefill.py`, `lesson_form.py`,
  `form_page.html`, README, CHANGELOG, `openspec/specs/scheduling/spec.md`.
- Схема БД и версия приложения не меняются.
