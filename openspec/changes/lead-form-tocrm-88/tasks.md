# Tasks

## 1. Модели и миграция

- [ ] 1.1 Добавить `app/lead/models/lead_form.py` (`LeadForm`) с константами `LEAD_FORM_FIELD_DEFAULTS`, `LEAD_FIELD_LABELS`, `LEAD_FIELD_KEYS` и проверкой названия/полей на уровне сервиса.
- [ ] 1.2 Добавить `app/lead/models/lead.py` (`Lead`) с константами `LEAD_STATUSES`, `LEAD_STATUS_LABELS`, JSON-снимком `fields`, `comment`, `status` с CHECK, FK `form_id` (CASCADE) и `student_id` (SET NULL).
- [ ] 1.3 Добавить `app/lead/models/lead_attempt.py` (`LeadAttempt`) с `UNIQUE(key, window_start)` и константами лимита/окна/хранения по образцу `BookingAttempt`.
- [ ] 1.4 Зарегистрировать модели в `app/models.py`, создать и применить autogenerate-миграцию Alembic; проверить `uv run alembic check`.
- [ ] 1.5 Написать `tests/test_lead_models.py`: сохранение формы/заявки, CHECK статуса, FK-каскады/SET NULL, JSON-снимок.

## 2. Сервисы форм и заявок

- [ ] 2.1 Написать чистый сервис `app/lead/services/fields.py`: конфигурация по умолчанию, нормализация, валидация названия/видимости/обязательности, снимок видимых полей, разбор публичной отправки (обязательность, email, лимиты длины).
- [ ] 2.2 Написать `app/lead/services/access.py`: ри-экспорт `require_tutor_id`, `get_owned_form`, `get_owned_lead`; чужие и несуществующие сущности — 404.
- [ ] 2.3 Написать сервисы списков `leads_list.py` (фильтр `new`/`processed`, сортировка `created_at DESC`, fallback имени/телефона) и `forms_list.py` (формы в порядке создания, агрегатные счётчики всего/необработанных без N+1).
- [ ] 2.4 Написать `app/lead/services/form_writer.py`: создание/обновление формы с валидацией конфигурации, без удаления и отключения.
- [ ] 2.5 Написать `app/lead/services/lead_writer.py`: смена статуса, сохранение внутреннего комментария, пометка `processed` и запись `student_id` при создании ученика.
- [ ] 2.6 Написать `app/lead/services/presentation.py`: подписи статусов, отображение даты/времени, прочерки, абсолютная ссылка `/f/<id>`, HTML-код iframe, регистрация хелперов в `app/templating.py`.
- [ ] 2.7 Добавить `tests/test_lead_fields.py` на конфигурацию, сброс обязательности у скрытых полей, ошибки пустой формы/без обязательных, снимок и разбор отправки.

## 3. Кабинет: страница, список, карточка, формы

- [ ] 3.1 Добавить `app/lead/views/page.py`: `GET /tutor/leads?tab=leads|forms`, нормализация неизвестной вкладки к `leads`, контекст сайдбара и вкладок.
- [ ] 3.2 Добавить `app/lead/views/leads_list.py` и `count.py`: партиалы `/tutor/leads/list`, `/tutor/leads/count`; ноль счётчика — пустое тело.
- [ ] 3.3 Добавить `app/lead/views/lead_card.py` и `lead_actions.py`: модалка карточки, сохранение комментария с подтверждением, смена статуса через htmx с `HX-Trigger: lead-saved` и уходом из фильтра.
- [ ] 3.4 Добавить `app/lead/views/form_dialog.py` и `form_save.py`: создание/редактирование формы, диалог с семью полями, ссылкой и iframe; после создания — диалог редактирования с id.
- [ ] 3.5 Собрать роутер модуля в `app/lead/views/__init__.py` (статические маршруты до `/{id}`), подключить в `main.py`, добавить каталог шаблонов в `app/templating.py`.
- [ ] 3.6 Создать шаблоны `app/lead/templates/lead/`: `index.html` (вкладки), `_leads.html` (таблица), `_lead_card.html`, `_form_dialog.html`, `_forms.html`; подключить `leads.js` до `alpine.min.js`.
- [ ] 3.7 Добавить пункт «Заявки» в `app/templates/sidebar.html` после «Броней» со счётчиком и `badge_trigger='lead-saved'`; обновить комментарий ключей `active_page`.
- [ ] 3.8 Тесты `tests/test_leads_page.py` и `tests/test_lead_card.py`: вкладки и URL-параметр, фильтр, сортировка, fallback колонок, прочерки, карточка, комментарий, статусы, htmx-ответы.

## 4. Публичная форма

- [ ] 4.1 Добавить сервис `app/lead/services/rate_limit.py`: ключ `sha256(form_id + client_fingerprint)`, окно/лимит/очистка по образцу броней, увеличение счётчика только после успешной валидации.
- [ ] 4.2 Добавить `app/lead/views/public_form.py`: `GET /f/{form_id}`, `POST /f/{form_id}/submit` без сессии; неизвестная форма — 404; ошибки валидации сохраняют значения; успех — экран «Заявка отправлена!» и создание `Lead` со снимком.
- [ ] 4.3 Создать `app/lead/templates/lead/public.html`: название формы, имя преподавателя, видимые поля с подписями в порядке ТЗ, кнопка «Отправить», экран успеха; без сайдбара и без поля «Комментарий».
- [ ] 4.4 Подключить публичный роутер в `main.py`; крыть `tests/test_public_lead_form.py`: рендер полей/переименований, скрытые поля, обязательность, email, успех, снимок, приватность, лимит и ротация User-Agent.

## 5. Создание ученика из заявки

- [ ] 5.1 Написать `app/lead/services/student_prefill.py`: значения формы ученика (`first_name` с fallback на имя родителя, `phone`, `email`), заметки с подписанными строками мессенджера/времени/комментария, строка контакта родителя с fallback `Родитель`.
- [ ] 5.2 Расширить `GET /tutor/students/new` необязательным `lead_id`: проверка владения заявкой (404), передача `rows` и `lead_id` в `form_context`.
- [ ] 5.3 Добавить в `form_context` и `student/_form.html` скрытое поле `lead_id`, не меняя обычное создание/редактирование.
- [ ] 5.4 Расширить `POST /tutor/students`: при `lead_id` проверить владение и отсутствие связи, создать ученика с контактом существующим `create_student`, пометить заявку `processed`, записать `student_id`; при htmx — `HX-Redirect` на карточку ученика, без htmx — 303.
- [ ] 5.5 В карточке заявки показывать «Создать ученика» или «Открыть ученика» для связанной заявки; повторное создание по связанной заявке отклонять.
- [ ] 5.6 Написать `tests/test_lead_prefill.py` и `tests/test_lead_student.py`: предзаполнение полей/контакта/заметок, fallback имени, создание Contact вместе с учеником, статус и student_id, редирект, ошибки валидации, запрет дубля.

## 6. Изоляция, статика и документация

- [ ] 6.1 Написать `tests/test_lead_isolation.py`: чужая заявка/форма — 404, список и счётчик только свои, без сессии — редирект на вход; публичная форма не раскрывает учеников и заявки.
- [ ] 6.2 Добавить `app/static/leads.js` (сброс обязательности у скрытых полей, копирование ссылки/iframe, подтверждение сохранения комментария); добавить правила новых BEM-классов в `app/static/styles.css` и проверить `tests/test_css_styles.py`.
- [ ] 6.3 Пересобрать иконки `uv run python scripts/build_icons.py` и проверить `tests/test_icons_bundle.py`.
- [ ] 6.4 Обновить `tests/test_sidebar.py` (при необходимости) под новый пункт меню; убедиться, что обход ссылок сайдбара не видит 404.
- [ ] 6.5 Обновить `CHANGELOG.md` и `README.md`, если меняется пользовательский сценарий; сверить формулировки с дельтой спек.
- [ ] 6.6 Запустить `uv run pytest -n auto`, `uv run alembic check`, `uvx ruff@0.15.20 check --select E9,F63,F7,F82 app/ tests/ main.py cron.py`.

## Workflow follow-up

- После реализации и зелёного полного прогона — архивировать change и синхронизировать дельты спек.
