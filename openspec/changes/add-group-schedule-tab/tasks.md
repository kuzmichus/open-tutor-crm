# Tasks

## 1. Сервисы

- [x] 1.1 `app/lesson/services/group_schedule.py`: активные серии группы
  (подзапрос DISTINCT series_id → серии, `until_date >=` локальная дата,
  сортировка `created_at ASC`), слоты отсортированы по (weekday,
  start_time) с подписями из `WEEKDAY_LABELS`; ближайший урок —
  `planned`, `starts_at > now_utc()`, LIMIT 1. Без FastAPI, без N+1.
- [x] 1.2 `app/lesson/services/presentation.py`: чистый хелпер приписки
  интервала (N=1 — пусто, иначе «Раз в N неделю/недели/недель») и
  заголовка серии «до ДД.ММ.ГГГГ»; регистрация в
  `register_template_helpers()`.

## 2. Веб-слой

- [x] 2.1 `app/lesson/views/group_schedule.py`: GET
  `/tutor/groups/{group_id}/schedule`, `require_tutor_id` +
  `get_owned_group` (чужая группа — 404); регистрация в
  `app/lesson/views/__init__.py`.
- [x] 2.2 `app/lesson/templates/lesson/_group_schedule.html`: блоки серий
  с заголовком и слотами «Пн 10:00–11:00»; пустое состояние с
  `calendar-days`; независимый блок «Ближайшее занятие» с кнопкой
  `hx-get="/tutor/lessons/{id}/edit"` в `#modal-lesson`; корень хранит
  подписку `lesson-saved from:body`.
- [x] 2.3 `app/group/templates/group/_manage.html`: заглушка
  `group-schedule-panel` заменена GET-слотом
  (`load, lesson-saved from:body`, `hx-target="this"`, outerHTML).
- [x] 2.4 BEM-правила панели в `app/static/styles.css` (рядом со стилями
  группы, дизайн-токены, плоские селекторы).

## 3. Тесты и документация

- [x] 3.1 `tests/test_group_schedule.py`: сортировка слотов, интервалы
  1/2/3/5, дата окончания, несколько серий по `created_at`, без
  дедупликации и дублей блока серии; истёкшая серия скрыта,
  `until_date = сегодня` активна; ближайший урок — ранний `planned` в
  будущем, исключение отменённых/перенесённых/прошедших/начавшихся;
  независимые пустые состояния; 404 чужой/несуществующей группы,
  редирект без сессии; hx-атрибуты строки и корня панели.
- [x] 3.2 `tests/test_group_manage.py`: слот расписания с обязательными
  htmx-атрибутами вместо проверки заглушки; тесты заглушек сводки
  «Общее» сохранены.
- [x] 3.3 Параметризованный тест русской плюрализации интервала
  (`tests/test_lesson_presentation.py`), включая 11–14 и 21–24.
- [x] 3.4 Синхронизация `openspec/specs/group-management/spec.md`
  (замена требования-заглушки), README.md и CHANGELOG.md.
