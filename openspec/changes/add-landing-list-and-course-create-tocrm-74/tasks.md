# Tasks

## 1. Реестр шаблонов и заглушки

- [ ] 1.1 Создать `app/landing/services/template_registry.py`: закрытый реестр шаблонов (`default` → `default_page.html.j2`, скрыт в селекте; `course` → «Онлайн-курс» → `course.html.j2`; `marathon` → «Марафон» → `marathon.html.j2`), шаблон по умолчанию `course` и проверку id из реестра. Проверка: юнит-тесты реестра в `tests/test_landing_create.py` проходят — доступные шаблоны только `course` и `marathon`, `default` в селект не попадает, неизвестный id отклоняется.
- [ ] 1.2 Создать заглушки `app/landing/templates/course.html.j2` и `marathon.html.j2`: полный HTML-документ (doctype, `<style>`, `<title>` из названия, демо-заголовок, кнопка `/s/<tutor_id>`), подстановки `title` и `tutor_id` экранируются, демо-места помечены `{# ДЕМО: … #}` и в готовый HTML не попадают. Проверка: тест рендера обеих заглушек проверяет разметку, ссылку `/s/<tutor_id>`, отсутствие маркеров Jinja и экранирование `<script>` в названии.
- [ ] 1.3 Расширить `create_landing()` в `app/landing/services/storage.py`: принимать готовый HTML черновика и атомарно создавать `draft.html` вместе с `meta.json`; ошибка рендера до вызова не оставляет на диске каталога и меты. Обновить `tests/test_landing_storage.py` под новое поведение (создание пишет и черновик). Проверка: `uv run pytest -q tests/test_landing_storage.py` зелёный.

## 2. Страница-список лендингов

- [ ] 2.1 Добавить чистый хелпер формата даты `ДД.ММ.ГГГГ` (для `None` — «—») в `app/landing/services/presentation.py`, зарегистрировать его фильтром в `app/templating.py`. Проверка: тест формата даты и прочерка зелёный.
- [ ] 2.2 Переделать `GET /tutor/landing` (`app/landing/views/page.py`, `app/landing/templates/landing/page.html`): заголовок `h1` «Лендинги», единый список из `list_landings()`, первая строка — главный лендинг с бейджем «главная» и всеми прежними действиями, ниже курсовые (название, адрес `/lp/<slug>` текстом и ссылкой в новой вкладке только у опубликованного, бейдж статуса, дата создания, без шаблона), пустое состояние с текстом «Курсовых лендингов пока нет», единственная кнопка «Создать лендинг» в шапке рядом с заголовком. Адрес и пункт сайдбара не менять. Проверка: `tests/test_landing_list.py` проверяет статусы, действия главного, пустое состояние, бейдж «главная», формат даты и прочерк.
- [ ] 2.3 Добавить новые BEM-классы списка в `app/static/styles.css`; если добавлены новые иконки — пересобрать набор `uv run python scripts/build_icons.py`. Проверка: `uv run pytest -q tests/test_css_styles.py tests/test_icons_bundle.py` зелёный.
- [ ] 2.4 Закрыть в `tests/test_landing_list.py` проверки границ: 404 вне `SINGLE_MODE` и редирект на вход без сессии. Проверка: `uv run pytest -q tests/test_landing_list.py` зелёный.
- [ ] 2.5 Обновить `README.md` и `CHANGELOG.md` (страница-список лендингов и создание курсового лендинга). Проверка: описание страницы `/tutor/landing` в README соответствует новому поведению.

## 3. Форма создания и создание курсового лендинга

- [ ] 3.1 Создать `app/landing/views/new_landing.py` — `GET /tutor/landing/new` с проверками `landing_enabled()` (404 в мульти-режиме) и `require_tutor_id` (303 на вход), и шаблон модалки `app/landing/templates/landing/_new_landing.html` с полями: название, слаг с неизменяемым префиксом `…/`, селект шаблонов из реестра (по умолчанию `course`), без полей контента. Проверка: тест `GET /tutor/landing/new` проверяет 200 с полями, 404 без `SINGLE_MODE` и 303 без сессии.
- [ ] 3.2 Добавить BEM-классы формы в `app/static/styles.css` и пересобрать иконки при необходимости. Проверка: `uv run pytest -q tests/test_css_styles.py tests/test_icons_bundle.py` зелёный.
- [ ] 3.3 Создать `app/landing/views/create_landing.py` — `POST /tutor/landing`: валидация названия `validate_title`, слага `validate_slug` и занятости `ERROR_SLUG_TAKEN`, id шаблона; при ошибке HTTP 200 с фрагментом формы, текстом ошибки и введёнными значениями; при успехе рендер черновика в строку и `create_landing`; htmx-запрос получает `HX-Redirect: /tutor/landing?status=created&slug=<slug>`, обычный — 303 на тот же адрес. Подключить роутеры `new_landing` и `create_landing` в `app/landing/views/__init__.py`. Проверка: `uv run pytest -q tests/test_landing_create.py` зелёный.
- [ ] 3.4 Добавить плашку «Лендинг создан: /lp/<slug>» в страницу списка (`page.py`): показывать только если слаг из `?slug=` есть среди курсовых в `list_landings()`, иначе список без плашки. Проверка: тесты плашки при известном, неизвестном, невалидном и отсутствующем слаге зелёные.
- [ ] 3.5 Написать `tests/test_landing_create.py`: валидация названия и слага (формат, резерв, занятость), неизвестный шаблон, успешное создание с черновиком из шаблона, `HX-Redirect` на htmx-запрос и 303 на обычный, ошибка рендера не оставляет файлов, 404 вне `SINGLE_MODE`, редирект на вход без сессии. Проверка: `uv run pytest -q tests/test_landing_create.py` зелёный.
- [ ] 3.6 Обновить `README.md` и `CHANGELOG.md` (форма создания, маршруты `/tutor/landing/new` и `POST /tutor/landing`, адрес и статусы курсовых лендингов). Проверка: документация описывает новые маршруты и поведение.

## 4. Итоговая проверка

- [ ] 4.1 Прогнать полный набор тестов `uv run pytest -n auto` и линт `uvx ruff@0.15.20 check --select E9,F63,F7,F82 app/ tests/ main.py cron.py`; убедиться, что всё зелёное и существующие тесты лендинга не сломаны.
- [ ] 4.2 Проверить `git status`: изменения только в коде и тестах задачи, документы `README.md`, `CHANGELOG.md`, `openspec/specs/landing-page/spec.md` (последний — при архивации), без лишних файлов на диске.

## Workflow follow-up

- После ревью и реализации архивировать чейндж `add-landing-list-and-course-create-tocrm-74` — при архивации дельта `specs/landing-page/spec.md` синхронизируется с основной спекой.
- Убедиться, что TOCRM-76 заменяет заглушки `course.html.j2` и `marathon.html.j2` без изменения реестра и маршрутов.
