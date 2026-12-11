# Tasks

## 1. Снимок волны и занятость

- [x] 1.1 Вынести `busy` в `SplitSnapshot` (`app/scheduling/services/split_data.py`): добавить поле `busy_by_date` и заполнить его уже посчитанным значением; проверить тестом, что снимок возвращает занятость той же даты, что и `free_by_member_by_date`.
- [x] 1.2 Добавить `app/scheduling/services/window_slot.py` с frozen-dataclass `WindowSlot` (`weekday`, `date`, `window_start_min`, `window_end_min`, `first_start_min`, `last_start_min`, `red_lead_min`, `red_tail_min`, `has_neighbor_before`, `has_neighbor_after`); проверить тестом на импорт и неизменяемость полей.

## 2. Каталог окон

- [x] 2.1 Написать чистый сервис `app/scheduling/services/window_catalog.py`: окна дня недели → строки каталога с 5-минутной сеткой, ближайшей датой, красными зонами; проверить `tests/test_scheduling_window_catalog.py` на окна с шагом 5, окно короче занятия, окно равное занятию.
- [x] 2.2 Покрыть тестами выбор ближайшей даты (первая дата с нужным окном, одна строка на день недели) и подсчёт `red_lead_min`/`red_tail_min` по занятости; проверить `uv run pytest -q tests/test_scheduling_window_catalog.py`.
- [x] 2.3 Добавить функцию допустимых стартов дня и общий проверочный цикл набора слотов (число = `lessons_per_week`, старт в позициях, дни не повторяются) в том же сервисе; проверить тестами на каждый вид нарушения.

## 3. Контекст секции

- [x] 3.1 Расширить `windows_context` (`app/scheduling/services/plan_view.py`): собрать строки каталога для одиночного плана и для подгруппы волны, прокинуть `windows_catalog` в контекст; проверить тестом `tests/test_scheduling_plan_screen.py`, что `windows_slots` больше нет, а строки каталога содержат все дни доступности.
- [x] 3.2 Прокинуть в контекст лимит флагов, признак неполного каталога и подписи красной зоны; проверить тестом на состояние «окон меньше, чем занятий в неделю».

## 4. Шаблон каталога

- [x] 4.1 Переписать макросы `single_plan` и `group_card` в `app/scheduling/templates/scheduling/_windows.html`: строка каталога — чекбокс, подпись окна, зона ползунка, сообщение о близости соседа; одна кнопка «Создать занятия» на волну.
- [x] 4.2 Проверить тестом партиала `/windows?run=1`, что в ответе есть флажки `name="slot"` со значениями `weekday:start_min`, подпись «окно с … до …» для широкого окна и кнопка создания при полном наборе (`uv run pytest -q tests/test_scheduling_plan_screen.py`).
- [x] 4.3 Добавить правила для новых BEM-классов каталога, ползунка и красной зоны в `app/static/styles.css`; проверить `uv run pytest -q tests/test_css_styles.py`.

## 5. Клиентское состояние и ползунок

- [x] 5.1 Добавить Alpine-фабрику `windowCatalog` в `app/static/scheduling.js`: `selected`, `positions`, `disabled` по лимиту и дню недели, переписывание `value` чекбокса при движении, доступность кнопки.
- [x] 5.2 Разметить строку каталога `input[type=range]` с `min`/`max`/`step` из строки и декоративной подложкой; проверить вручную на деv-сервере (перетаскивание, шаг 5 минут, крайние позиции, клавиатура).
- [x] 5.3 Проверить тестом страницы черновика, что без JS чекбоксы имеют значение по умолчанию и форма отправляется (`uv run pytest -q tests/test_scheduling_pages.py`).

## 6. Проверка POST и создание серии

- [x] 6.1 Удалить `_subgroup_changed` и заменить его проверкой допустимости каждого слота в `app/scheduling/views/create_window_lessons.py`; проверить `tests/test_scheduling_create_lessons.py` на валидный набор, недопустимый слот, пересечение слотов и устаревшую страницу.
- [x] 6.2 Научить путь без `member_ids` принимать набор `slot` (а не только одно `weekday`/`start_min`), сохранив совместимость со старым режимом; проверить тестом на черновик с составом, равным целиком, и N слотами.
- [x] 6.3 Запустить `uv run pytest -q tests/test_scheduling_create_lessons.py tests/test_scheduling_auto_split.py tests/test_scheduling_plan_screen.py` и убедиться, что переписанные ожидания зелёные.

## 7. Документация и артефакты

- [x] 7.1 Обновить `CHANGELOG.md` и, если изменился пользовательский сценарий составления расписания, `README.md`; сверить формулировки с дельтой спеки.
- [x] 7.2 Пересобрать иконки, если в шаблоне появились новые (`uv run python scripts/build_icons.py`), и прогнать `uv run pytest -n auto`.

## Workflow follow-up

- Архив change'а после реализации и зелёного полного прогона.
- Проверить, что накопившиеся дельты `add-scheduling-*` не конфликтуют при синхронизации спек.
