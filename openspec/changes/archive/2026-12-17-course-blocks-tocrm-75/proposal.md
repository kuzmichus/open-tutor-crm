# Proposal

## Why

В редакторе лендинга уже есть блоки главной страницы, но нет курсовых
секций: репетитор, создавший курсовой лендинг, не может собрать его из
готовых блоков «О курсе», «Программа курса», «Тарифы участия»,
«О преподавателе» и «Отзывы о курсе». От этих блоков также зависит
TOCRM-76: шаблоны «Онлайн-курс» и «Марафон» собираются из той же
разметки.

## What Changes

- Пять новых шаблонов разметки в `app/landing/templates/blocks/`:
  `course-about.html.j2`, `course-program.html.j2`,
  `course-pricing.html.j2`, `course-teacher.html.j2`,
  `course-reviews.html.j2`.
- В `BLOCK_TEMPLATES` (`app/landing/services/blocks.py`) добавляются
  блоки `course-about`, `course-program`, `course-pricing`,
  `course-teacher`, `course-reviews` в новой категории `course`
  («Курсовые блоки»), после «Блоков лендинга» и перед «Базовыми».
  Набор остаётся единым для всех лендингов, включая главный, без
  фильтрации по типу.
- Блоки используют только существующие классы и CSS-переменные
  `default_page.html.j2`, без новых правил CSS; у секций уникальные
  якоря `course-about`, `course-program`, `course-pricing`,
  `course-teacher`, `course-reviews`.
- Разметка: «О курсе» — `.section` + `.education` из 4 пунктов;
  «Программа курса» — `<ol class="steps">` из 5 шагов; «Тарифы участия» —
  `.pricing` + три `.plan` со средней `.plan--popular`; «О преподавателе» —
  `.about` с некликабельным плейсхолдером `.about__media`; «Отзывы о
  курсе» — `.reviews` + три `figure.review`.
- Демо-контент курсовой, иконки — инлайновые SVG без `data-lucide` и без
  пересборки `icons.js`.
- CTA во всех пяти блоках ведут на `/s/<tutor_id>` через `{{ cta_url | e }}`;
  в каждой карточке тарифа своя CTA. Произвольная ссылка меняется
  настройками ссылки GrapesJS, отдельного механизма ссылок не добавляется.
- Русская локаль `i18n-ru.js`: подписи пяти блоков и категории
  «Курсовые блоки».
- Тесты: состав и порядок блоков, CTA, русские подписи, HTTP-круглый трип
  сохранения для всех пяти блоков, свежесть артефактов (иконки, локаль).

**Вне области:**

- Шаблоны `course.html.j2` и `marathon.html.j2` — TOCRM-76; заглушки не
  трогаются и fallback-стили в них не добавляются.
- Новые CSS-правила в `default_page.html.j2` и `app/static/styles.css`.
- Отдельный механизм произвольных ссылок для кнопок.
- Выбор картинки для «О преподавателе» через Asset Manager
  (`data-landing-image`).
- Фильтрация блоков по типу лендинга.
- Редактор и действия под конкретный слаг — TOCRM-77.

## Capabilities

### New Capabilities

Нет.

### Modified Capabilities

- `landing-page`: набор блоков лендинга расширяется пятью курсовыми
  блоками в отдельной категории «Курсовые блоки», с русскими подписями,
  CTA на страницу записи и сохранением разметки при круглом трипе
  редактора.

## Impact

- Код: `app/landing/services/blocks.py` (константы категорий и
  `BLOCK_TEMPLATES`), новые шаблоны
  `app/landing/templates/blocks/course-*.html.j2`.
- Статика: `app/static/dist/grapesjs/i18n-ru.js` (подписи блоков и
  категории); `app/static/icons.js` не меняется.
- Тесты: `tests/test_landing_blocks.py` (и при необходимости
  `tests/test_landing_editor.py`).
- Документация: `openspec/specs/landing-page/spec.md` (при архивации
  чейнджа), `README.md`, `CHANGELOG.md`.
