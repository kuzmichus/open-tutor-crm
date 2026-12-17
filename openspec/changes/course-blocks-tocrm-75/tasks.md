# Tasks

## 1. Разметка курсовых блоков

- [ ] 1.1 Создать `app/landing/templates/blocks/course-about.html.j2`: `.section` с `.section__head`/`.section__lead`, список `.education` из 4 пунктов с инлайновыми SVG, якорь `course-about`, CTA на `{{ cta_url | e }}`; проверить `landing_blocks("/s/tutor-id")` на наличие класса `.education`, 4 пунктов и ссылки.
- [ ] 1.2 Создать `course-program.html.j2`: `<ol class="steps">` из 5 `<li class="step">` с `.step__icon`/`.step__title`/`.step__text`, якорь `course-program`, CTA; проверить рендер и число шагов.
- [ ] 1.3 Создать `course-pricing.html.j2`: `.pricing` с тремя `.plan`, средняя с `.plan--popular` и `.plan__badge`, `.plan__list` с иконками, якорь `course-pricing`, CTA в каждой карточке; проверить три `href="/s/tutor-id"`.
- [ ] 1.4 Создать `course-teacher.html.j2`: `.about` с `.about__media` (inline SVG и «Фото преподавателя»), `.section__text`/`.section__meta`, якорь `course-teacher`, CTA; проверить отсутствие `data-landing-image`.
- [ ] 1.5 Создать `course-reviews.html.j2`: `.reviews` с тремя `figure.review` (`.review__quote`, `.review__author`, `.review__avatar`, `.review__name`, `.review__result`), якорь `course-reviews`, CTA; проверить рендер трёх отзывов.
- [ ] 1.6 Убедиться, что в новых шаблонах нет ведущих/хвостовых отступов и используются только классы и CSS-переменные `default_page.html.j2`, без новых CSS-правил; проверить `block["content"] == block["content"].strip()`.

## 2. Регистрация блоков и категория

- [ ] 2.1 В `app/landing/services/blocks.py` добавить категорию `course`, поставить её в `BLOCK_CATEGORIES` после `landing` и перед `basic`; проверить `test_blocks_use_only_known_categories` и `test_blocks_are_grouped_into_categories`.
- [ ] 2.2 Добавить пять записей в `BLOCK_TEMPLATES` после `footer` и перед `heading` в порядке «О курсе», «Программа курса», «Тарифы участия», «О преподавателе», «Отзывы о курсе»; проверить порядок `landing`, затем пять курсовых, затем `basic` и `layout`.
- [ ] 2.3 Убедиться, что `landing_blocks(cta_url)` не фильтрует блоки по типу лендинга и возвращает все пять курсовых блоков с подставленным `cta_url`.

## 3. Русская локаль

- [ ] 3.1 В `app/static/dist/grapesjs/i18n-ru.js` добавить в `blockManager.labels` подписи `course-about`, `course-program`, `course-pricing`, `course-teacher`, `course-reviews` и в `blockManager.categories` подпись `course: 'Курсовые блоки'`; проверить `test_locale_has_labels_for_every_block` и что английских подписей новых блоков нет.

## 4. Тесты

- [ ] 4.1 В `tests/test_landing_blocks.py` добавить проверки состава пяти блоков, категории `course`, порядка и единого набора без фильтрации; проверить `uv run pytest -q tests/test_landing_blocks.py`.
- [ ] 4.2 Добавить проверки разметки: уникальные якоря, 4 пункта `.education`, 5 `.step`, 3 `.plan` и средний `.plan--popular`, `.about__media` без `data-landing-image`, 3 `figure.review`, инлайновые SVG; проверить прохождение тестов.
- [ ] 4.3 Добавить проверку CTA: `href="/s/<tutor_id>"` в каждом из пяти блоков и ровно три ссылки в `course-pricing`; проверить тестом через `landing_blocks("/s/tutor-id")`.
- [ ] 4.4 Добавить HTTP-тест круглого трипа для всех пяти блоков: `POST /tutor/landing/draft` с `content` и CSS редактора, затем `GET /tutor/landing/editor` и проверка классов, демо-текста и CTA в JSON `landing-draft` и в `draft.html`; проверить `uv run pytest -q tests/test_landing_blocks.py tests/test_landing_editor.py`.
- [ ] 4.5 Проверить свежесть артефактов: `uv run pytest -q tests/test_icons_bundle.py tests/test_css_styles.py` и убедиться, что `app/static/icons.js` не изменился.

## 5. Документация

- [ ] 5.1 Обновить пункт «Блоки» в `README.md`: упомянуть категорию «Курсовые блоки» с пятью секциями и CTA на `/s/<tutor_id>`; проверить текст раздела «Лендинг».
- [ ] 5.2 Добавить запись в `CHANGELOG.md` в `[Unreleased] → Добавлено` о курсовых блоках (TOCRM-75); проверить формат по соседним записям.
- [ ] 5.3 Сверить реализацию с delta-спекой `openspec/changes/course-blocks-tocrm-75/specs/landing-page/spec.md`; требования к наборам блоков, CTA, подписям и круглому трипу должны совпадать.

## 6. Интеграционная проверка

- [ ] 6.1 Запустить `uv run pytest -n auto` и убедиться, что все тесты зелёные, включая проверки доступа редактора (404 без `SINGLE_MODE`, редирект на вход без сессии).
- [ ] 6.2 Запустить `uvx ruff@0.15.20 check --select E9,F63,F7,F82 app/ tests/ main.py cron.py` и убедиться в отсутствии ошибок.

## Workflow follow-up

- После ревью и приёмки перенести требования из delta-спеки чейнджа в `openspec/specs/landing-page/spec.md` и заархивировать чейндж.
- Проверить, что TOCRM-76 использует разметку новых блоков при сборке шаблонов «Онлайн-курс» и «Марафон».
