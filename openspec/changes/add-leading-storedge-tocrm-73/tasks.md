# Tasks

## 1. Слаг и название

- [x] 1.1 Создать `app/landing/services/slug.py`. В нём:
  - `SLUG_PATTERN`;
  - кортеж `RESERVED_SLUGS = ("main", "assets", "lp")`;
  - `validate_slug(value) -> list[str]` и `validate_title(value) -> list[str]` (strip, не длиннее 100 знаков), ошибки на русском.

  Docstring на русском объясняет, почему регистр не нормализуется и почему шаблон защищает от обхода каталога.
- [x] 1.2 Написать `tests/test_landing_slug.py`. Валидны: `abc`, `python-course`, слаг ровно 50 знаков. Отклоняются:
  - `ab`, слаг из 51 знака;
  - `Python`, `курс`, `-course`, `course-`, `a_b`, `..`, `a/b`;
  - `main`, `assets`, `lp`;
  - пустое и пробельное название, название из 101 знака.

  Проверка: `uv run pytest -q tests/test_landing_slug.py`.

## 2. Мета и раскладка хранилища

- [x] 2.1 Добавить frozen-dataclass `LandingMeta` (`slug`, `title`, `template`, `created_at`) в `app/landing/services/landing_meta.py`. Рядом — константы `MAIN_SLUG = "main"`, `MAIN_TITLE = "Главная страница"`, `DEFAULT_TEMPLATE_ID = "default"`.
- [x] 2.2 Изменить `LandingStorage` в `app/landing/services/storage.py`:
  - конструктор `LandingStorage(root, slug=MAIN_SLUG)` и свойство `landing_dir`;
  - пути `draft_path`, `index_path`, `prev_path` и новый `meta_path` считаются от `landing_dir`, `assets_dir` остаётся от `root`;
  - обновить module docstring с раскладкой.
- [x] 2.3 Добавить в хранилище чтение и запись меты:
  - `read_meta()` → `LandingMeta | None`. Валидны непустые `title`/`template`; `slug` берётся из имени каталога, при расхождении — `WARNING`; без `created_at` берётся `st_mtime` в UTC;
  - для главного — мета по умолчанию при отсутствии или ошибке, при ошибке ещё и `WARNING`;
  - `write_meta(...)`: `ensure_ascii=False`, `indent=2`, `utcnow()`, через `_write_atomic`;
  - логгер `logging.getLogger("landing")`.
- [x] 2.4 В `save_draft` и `publish` главного лендинга записывать `main/meta.json` по умолчанию, если файла ещё нет. Чтение (`has_draft`, `has_published`, `read_draft_html`, `list_assets`) по-прежнему ничего не создаёт.
- [x] 2.5 Переписать `tests/test_landing_storage.py` под `main/`:
  - пустой корень не создаётся;
  - черновик пишется в `main/draft.html`;
  - публикация и снятие с публикации работают внутри каталога, курсовой лендинг их не задевает;
  - ассеты лежат в `root/assets`;
  - мета: запись UTF-8 без экранирования, `slug` из каталога с предупреждением при расхождении, подстановка `created_at`, мета главного по умолчанию и при битом файле;
  - `meta.json` главного появляется при первой записи.

  Проверка: `uv run pytest -q tests/test_landing_storage.py`.

## 3. Ленивая миграция

- [x] 3.1 Реализовать `migrate_legacy_layout(root)` в `storage.py`:
  - выход без побочных эффектов и логов, если в корне нет старых файлов;
  - пофайловый `os.replace` в `main/`, `FileNotFoundError` игнорируется;
  - при конфликте `main/` не трогается, пишется `WARNING`;
  - на каждый перенос — `INFO`;
  - `main/meta.json` пишется последним.

  Вызывать функцию из `get_storage(slug=MAIN_SLUG)`.
- [x] 3.2 Написать `tests/test_landing_migration.py`:
  - перенос `draft.html`, `index.html`, `index.prev.html`, `assets/` остаётся на месте;
  - пустой корень не создаётся, лог пуст (`caplog`);
  - повторный вызов ничего не меняет;
  - исчезнувший источник не вызывает ошибки;
  - конфликт не перезаписывает `main/`, файл корня остаётся, есть `WARNING`;
  - мета появляется после файлов.
- [x] 3.3 HTTP-тест в `tests/test_landing_public.py`: старые файлы в корне → `GET /` отдаёт ту же страницу с `Cache-Control: no-cache`, `/landing-assets/<имя>` отвечает 200.

## 4. Перечень и создание лендингов

- [x] 4.1 Реализовать в `storage.py` функции `get_landing(slug)`, `list_landings()` и `create_landing(slug, title, template)`:
  - порядок перечня: главный, затем курсовые по `created_at` по убыванию, при равенстве — по слагу; пропуски — по design;
  - `create_landing`: повторная проверка слага, его занятости и названия; `mkdir(exist_ok=False)`, при `FileExistsError` — «слаг занят»; при ошибке — `ValueError` с русским текстом; черновик не пишется.
- [x] 4.2 Тесты в `tests/test_landing_storage.py`:
  - создание даёт каталог и мету без черновика;
  - занятый слаг, зарезервированный слаг и пустое название дают `ValueError`, диск не меняется;
  - порядок перечня;
  - пропуск скрытых записей, файлов, `assets`, невалидных имён и каталога без меты (с `WARNING`);
  - пустой корень → только главный.

## 5. Публичная отдача

- [x] 5.1 Расширить `published_landing(slug=MAIN_SLUG)` в `app/landing/services/access.py`: сингл-режим, `validate_slug` до диска для курсовых, валидная мета, есть `index.html`. `app/common/views/index.py` продолжает вызывать её без аргументов, поведение `GET /` прежнее.
- [x] 5.2 Создать `app/landing/views/public_page.py` с `router = APIRouter()` и маршрутом `GET /lp/{slug}`:
  - `main` → 404;
  - `None` → `HTTPException(404)`;
  - иначе `FileResponse(text/html, Cache-Control: no-cache)`.

  Подключить в `app/landing/views/__init__.py`, обновить docstring сборки роутера.
- [x] 5.3 Тесты в `tests/test_landing_public.py`, все через HTTP:
  - анонимный `/lp/<slug>` → 200 с содержимым и `no-cache`;
  - 404 в мульти-режиме при опубликованном файле;
  - 404 для неизвестного слага, `Python`, `ab`, `assets`, `lp`, `/lp/main` при опубликованном главном;
  - 404 при удалённой или битой мете и для черновика без публикации;
  - 404 для `/lp` и `/lp/`;
  - `GET /` не меняется от публикации курсового лендинга.

## 6. Регресс существующих тестов

- [x] 6.1 Обновить в `tests/test_landing_page.py` и `tests/test_landing_editor.py` прямые пути `landing_root / "draft.html"` / `"index.html"` на `landing_root / "main" / ...`. Убедиться, что `tests/test_landing_assets.py` и `tests/test_landing_blocks.py` зелёные без изменений.
- [x] 6.2 Прогнать `uv run pytest -n auto` и `uvx ruff@0.15.20 check --select E9,F63,F7,F82 app/ tests/ main.py cron.py`.

## 7. Документация

- [x] 7.1 README.md:
  - таблица переменных: описание `LANDING_ROOT`;
  - схема раскладки с `main/`, `<slug>/`, `meta.json`, общим `assets/`;
  - абзац про публичный адрес `/lp/<slug>` и 404-случаи;
  - ленивая миграция и резервная копия всего каталога.
- [x] 7.2 CHANGELOG.md, секция `[Unreleased]`:
  - новая раскладка и `/lp/<slug>` (TOCRM-73);
  - автоматический перенос старых файлов в `main/`;
  - ручной откат на прошлую версию: перенести `draft.html`, `index.html`, `index.prev.html` из `main/` в корень.

## Workflow follow-up

- При архивации обновить `## Purpose` в `openspec/specs/landing-page/spec.md`: «одна страница на установку» больше не верно, теперь это главная страница и курсовые лендинги по `/lp/<slug>`.
- Архив change'а — после зелёного полного прогона. API хранилища (`get_storage(slug)`, `list_landings`, `create_landing`) — точка опоры TOCRM-74 и TOCRM-77.
