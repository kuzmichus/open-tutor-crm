# Proposal

## Why

После TOCRM-73 в хранилище можно держать несколько лендингов, но репетитор
видит и редактирует только главный: страница `/tutor/landing` показывает
состояние одной страницы, а создать курсовой лендинг из интерфейса нельзя.
Задача TOCRM-74 открывает список всех лендингов и создание курсового лендинга
из библиотеки шаблонов — следующий шаг эпика TOCRM-72 перед редактором под
слаг (TOCRM-77) и готовыми шаблонами (TOCRM-76).

## What Changes

- Страница `/tutor/landing` становится списком лендингов: первой строкой
  главный лендинг с бейджем «главная» и всеми текущими действиями, ниже —
  курсовые со статусом («Опубликован», «Черновик», «Пусто»), адресом
  `/lp/<slug>` и датой создания. Заголовок `h1` — «Лендинги»; адрес страницы
  и пункт сайдбара не меняются.
- В шапке страницы появляется кнопка «Создать лендинг», открывающая модалку
  в `#modal` (`GET /tutor/landing/new`). Поля формы: название, слаг (вручную,
  с префиксом адреса), выбор шаблона из библиотеки. Полей контента нет.
- `POST /tutor/landing` валидирует название (`validate_title`), слаг
  (`validate_slug` и занятость `ERROR_SLUG_TAKEN`) и id шаблона. Ошибка
  возвращает фрагмент формы с текстом и введёнными значениями (HTTP 200).
  Успех рендерит черновик из выбранного шаблона и создаёт каталог, мету и
  `draft.html`; htmx-запрос получает `HX-Redirect`, обычный — 303 на
  `/tutor/landing?status=created&slug=<slug>` с плашкой об успехе.
- В модуле появляется реестр шаблонов (`default` скрыт в селекте, `course` и
  `marathon` — с заглушками `course.html.j2` и `marathon.html.j2` в
  `app/landing/templates/`). Заглушки получают `title` и `tutor_id` и в
  TOCRM-76 заменяются готовой вёрсткой.
- Все новые роуты доступны только в `SINGLE_MODE` (иначе 404) и требуют
  сессию репетитора (`require_tutor_id`).

Вне задачи: редактор и действия под слаг (TOCRM-77), готовые шаблоны
«Онлайн-курс» и «Марафон» (TOCRM-76), курсовые блоки (TOCRM-75), метаданные
(title/description/картинка для соцсетей), правка HTML/CSS (TOCRM-78),
создание OpenSpec-чейнджа отдельной командой не касается.

## Capabilities

### New Capabilities

Нет.

### Modified Capabilities

- `landing-page`: страница управления лендингом превращается в список
  лендингов с созданием курсового лендинга из шаблона; закрытый реестр
  шаблонов и рендер заглушки черновика при создании.

## Impact

- Код: `app/landing/views/page.py`, `app/landing/views/__init__.py`,
  новые `app/landing/views/new_landing.py` и
  `app/landing/views/create_landing.py`, новый сервис реестра шаблонов
  `app/landing/services/template_registry.py`, `app/landing/services/storage.py`
  (`create_landing` получает готовый HTML черновика), шаблоны
  `app/landing/templates/landing/*`, новые заглушки
  `app/landing/templates/course.html.j2` и `marathon.html.j2`, фильтр даты
  в `app/landing/services/presentation.py` (или `template.py`).
- Статика: новые BEM-классы в `app/static/styles.css`, пересборка набора
  иконок при добавлении иконок.
- Тесты: `tests/test_landing_list.py`, `tests/test_landing_create.py`.
- Документация: обновление `openspec/specs/landing-page/spec.md` (при
  архивации чейнджа), `README.md` и `CHANGELOG.md`.
