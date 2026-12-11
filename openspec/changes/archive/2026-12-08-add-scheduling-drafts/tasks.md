# Tasks

## 1. Общий код и модели

- [x] 1.1 `app/common/services/weekdays.py`: `WEEKDAY_LABELS`, границы
  дня (0–6), `weekday_is_valid`; unavailability импортирует и реэкспортирует.
- [x] 1.2 `app/common/services/plural.py`: `plural(count, one, few, many)`.
- [x] 1.3 `app/scheduling/models/schedule_draft.py`: `ScheduleDraft` —
  id String(36)+uuid4, `tutor_id` FK CASCADE, name String(100),
  min/max members (1–10, CHECK `min <= max`), duration (CHECK по
  `LESSON_DURATIONS`), lessons_per_week (1–7), created/updated.
- [x] 1.4 `app/scheduling/models/schedule_draft_member.py`:
  `ScheduleDraftMember` — FK CASCADE на черновик и ученика с индексами,
  `UNIQUE(draft_id, student_id)`, момент добавления.
- [x] 1.5 `app/scheduling/models/schedule_draft_interval.py`:
  `ScheduleDraftInterval` — weekday 0–6, start/end_min 0–1439,
  CHECK `end_min > start_min`, created.
- [x] 1.6 Регистрация моделей в `app/models.py`; autogenerate-миграция
  `d09778c5553f_add_scheduling_drafts`, `alembic upgrade head`,
  `alembic check`.

## 2. Сервисы

- [x] 2.1 `services/access.py`: `get_owned_schedule_draft` (делегирует
  `get_owned_entity`), `get_owned_member` и `get_owned_interval` через
  проверку `draft_id` (чужая строка = несуществующая, 404); ри-экспорт
  `require_tutor_id`.
- [x] 2.2 `services/drafts.py`: список черновиков с числом состава,
  `draft_page_context`-выборки состава и интервалов, `interval_exists`,
  `member_student_ids`.
- [x] 2.3 `services/draft_form.py`: разбор и валидация формы черновика —
  `(данные, ошибки)`, мусорное число = отдельное сообщение без дублей,
  `empty_draft_form(default_duration)`.
- [x] 2.4 `services/draft_writer.py`: создание (снимок длительности уже
  в данных формы) и обновление с проверкой правил.
- [x] 2.5 `services/members.py`: `add_member` (проверка повтора +
  перехват UNIQUE-гонки), `delete_member`, варианты пикера из
  `group.services.members.addable_students` (исключая добавленных).
- [x] 2.6 `services/intervals.py`: разбор HH:MM в минуты, валидация
  (день, границы, `end > start`), `add_interval` с точным дублем как
  ошибкой формы, `delete_interval`.
- [x] 2.7 `services/panel_context.py`: контексты списка, карточки и обеих
  панелей; `services/presentation.py`: подписи параметров, счётчика и
  интервалов + `register_template_helpers()`.

## 3. Вьюхи и шаблоны

- [x] 3.1 Вьюхи: страница списка, партиал сетки, модалка создания,
  POST создания, карточка черновика, модалка редактирования, POST
  обновления, POST удаления (двухшаговое подтверждение), GET/POST панели
  учеников, POST удаления участника, GET/POST панели интервалов, POST
  удаления интервала. Статические маршруты до `/{draft_id}`.
- [x] 3.2 Шаблоны `templates/scheduling/`: `index.html`, `_grid.html`,
  `_card.html`, `_draft_form.html`, `draft.html`, `_members.html`,
  `_intervals.html` — наследуют `base.html`, пустые состояния, модалка в
  `#modal`, событие `schedule-saved` / `schedule-deleted`.
- [x] 3.3 `app/static/scheduling.js`: Alpine-фабрика `schedulingPicker`
  на общем `createPersonPicker`; подключение до `alpine.min.js` в блоке
  `head` страниц модуля.
- [x] 3.4 Регистрация: `TEMPLATE_DIRS` (+ неймспейс `scheduling`),
  роутер в `main.py`, пункт сайдбара «Расписание» (`calendar-days`).

## 4. Стили и артефакты

- [x] 4.1 BEM-классы модуля в `app/static/styles.css` плоскими
  селекторами на токенах темы; `scheduling` в `TEMPLATE_SETS`
  `tests/test_css_styles.py`.

## 5. Тесты

- [x] 5.1 `tests/test_scheduling_models.py`: дефолты, uuid/метки времени,
  CHECK-ограничения (состав, порядок, длительность, занятия, день, минуты,
  `end > start`), UNIQUE пары, ученик в двух черновиках, каскады
  (черновик, репетитор, ученик).
- [x] 5.2 `tests/test_scheduling_pages.py`: доступ без сессии (303),
  заголовок и кнопка, активный пункт сайдбара, пустые состояния,
  подключение `scheduling.js` до Alpine, карточки и партиалы, чужие
  черновики скрыты, панели и их пустые состояния.
- [x] 5.3 `tests/test_scheduling_crud.py`: создание (сохранение полей,
  303 без JS, ошибки форм, один вывод мусорного числа), редактирование,
  двухшаговое удаление и каскад, состав (добавление, дубль, 303,
  исключение из пикера, архивный не предлагается, удаление строки),
  интервалы (добавление, дубль, пересечение, порядок, сохранение ввода
  при ошибке, удаление, 303).
- [x] 5.4 `tests/test_scheduling_isolation.py`: чужой черновик и его
  строки — 404 на всех маршрутах (страница, edit, update, delete,
  панели, добавление и удаление участника/интервала), несуществующий —
  404, сетка чужого не показывает черновик.
- [x] 5.5 `tests/test_scheduling_forms.py`: `parse_draft_form` /
  `parse_interval_form` без HTTP, правила, подписи `presentation.py`.

## 6. Спецификация

- [x] 6.1 `openspec/specs/scheduling/spec.md` — требования и сценарии.
- [x] 6.2 Delta-спека change'а (`specs/scheduling/spec.md`, ADDED).
- [x] 6.3 `README.md` (раздел «Возможности») и `CHANGELOG.md` (`[Unreleased]`):
  краткое описание раздела «Расписание» и его границ для пользователя.
