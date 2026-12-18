"""Тесты набора блоков редактора лендинга.

Проверяется, что панель «Блоки» GrapesJS наполняется готовыми секциями
лендинга в дизайне CRM и простыми элементами, что подписи блоков есть в
русской локали и что блок «Изображение» открывает Asset Manager сразу
после вставки.

Доступ и сохранение редактора живут в `test_landing_editor.py`, загрузка
картинок — в `test_landing_assets.py`.
"""

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from decimal import Decimal
from pathlib import Path

import pytest

from app.config import settings
from app.landing.services.blocks import (
    BLOCK_CATEGORIES,
    CATEGORY_BASIC,
    CATEGORY_COURSE,
    CATEGORY_LANDING,
    CATEGORY_LAYOUT,
    landing_blocks,
)
from app.landing.services.storage import LandingStorage

PASSWORD = "Секретный-Пароль-1"
EMAIL = "landing-blocks@example.com"

VENDOR_DIR = Path(__file__).resolve().parents[1] / "app" / "static" / "dist" / "grapesjs"


@pytest.fixture()
def landing_root(tmp_path, monkeypatch):
    """Изолированный каталог лендинга на время теста."""
    root = tmp_path / "landing"
    monkeypatch.setattr(settings, "landing_root", str(root))
    return root


@pytest.fixture()
def single_mode(monkeypatch):
    """Включает сингл-режим: фича лендинга доступна."""
    monkeypatch.setattr(settings, "single_mode", True)


def _login(client, email=EMAIL):
    return client.post(
        "/tutor/login",
        data={"email": email, "password": PASSWORD},
        follow_redirects=False,
    )


@pytest.fixture()
def owner(client, tutor_factory, landing_root, single_mode):
    """Репетитор с заполненным профилем, вошедший в клиент."""
    tutor_id = tutor_factory(
        name="Анна Иванова",
        email=EMAIL,
        password=PASSWORD,
        subject="математике",
        about="Готовлю к экзаменам.",
        experience="8 лет",
        hourly_rate=Decimal("1200"),
        phone="+7 (999) 123-45-67",
    )
    _login(client)
    return tutor_id


def _draft_payload(response):
    """Достаёт JSON черновика из `<script id="landing-draft">`."""
    match = re.search(
        r'<script type="application/json" id="landing-draft">(.*?)</script>',
        response.text,
        re.DOTALL,
    )
    assert match is not None, "JSON черновика не найден в странице редактора"
    return json.loads(match.group(1))


def _blocks_payload(response):
    """Достаёт JSON блоков из `<script id="landing-blocks">`."""
    match = re.search(
        r'<script type="application/json" id="landing-blocks">(.*?)</script>',
        response.text,
        re.DOTALL,
    )
    assert match is not None, "JSON блоков не найден в странице редактора"
    return json.loads(match.group(1))


# --------------------------------------------------------------------------
# Набор блоков как данные
# --------------------------------------------------------------------------


def test_landing_blocks_cover_main_sections():
    """В наборе есть все секции структуры ТЗ и служебные блоки."""
    blocks = landing_blocks("/s/tutor-id")
    ids = [block["id"] for block in blocks]

    for block_id in (
        "header",
        "hero",
        "price",
        "about",
        "education",
        "reviews",
        "steps",
        "faq",
        "signup",
        "contacts",
        "footer",
    ):
        assert block_id in ids, f"нет секции {block_id}"
    for block_id in ("heading", "text", "image", "button", "divider"):
        assert block_id in ids, f"нет базового блока {block_id}"
    for block_id in ("column2", "column3"):
        assert block_id in ids, f"нет блока раскладки {block_id}"


def test_landing_blocks_follow_page_order():
    """Секции в панели идут в том же порядке, что и на странице."""
    ids = [block["id"] for block in landing_blocks("/s/tutor-id")]
    sections = [
        block_id
        for block_id in ids
        if block_id
        in {"header", "hero", "price", "about", "education", "reviews", "steps", "faq", "signup", "contacts", "footer"}
    ]

    assert sections == [
        "header",
        "hero",
        "price",
        "about",
        "education",
        "reviews",
        "steps",
        "faq",
        "signup",
        "contacts",
        "footer",
    ]


def test_blocks_use_only_known_categories():
    """Каждый блок отнесён к одной из объявленных категорий."""
    for block in landing_blocks("/s/tutor-id"):
        assert block["category"] in BLOCK_CATEGORIES, block["id"]


def test_blocks_are_grouped_into_categories():
    """Секции лендинга, курсовые блоки, простые элементы и раскладка — в своих группах."""
    by_id = {block["id"]: block for block in landing_blocks("/s/tutor-id")}

    assert by_id["hero"]["category"] == CATEGORY_LANDING
    assert by_id["text"]["category"] == CATEGORY_BASIC
    assert by_id["column2"]["category"] == CATEGORY_LAYOUT
    assert list(BLOCK_CATEGORIES) == [
        CATEGORY_LANDING,
        CATEGORY_COURSE,
        CATEGORY_BASIC,
        CATEGORY_LAYOUT,
    ]


COURSE_BLOCK_IDS = (
    "course-about",
    "course-program",
    "course-pricing",
    "course-teacher",
    "course-reviews",
)


def test_course_blocks_registered_in_order_after_landing():
    """Пять курсовых блоков идут после блоков лендинга и перед базовыми."""
    blocks = landing_blocks("/s/tutor-id")
    ids = [block["id"] for block in blocks]
    by_id = {block["id"]: block for block in blocks}

    assert [block_id for block_id in ids if block_id.startswith("course-")] == list(
        COURSE_BLOCK_IDS
    )
    for block_id in COURSE_BLOCK_IDS:
        assert by_id[block_id]["category"] == CATEGORY_COURSE

    course_indices = [ids.index(block_id) for block_id in COURSE_BLOCK_IDS]
    assert max(ids.index(block_id) for block_id in ids if by_id[block_id]["category"] == CATEGORY_LANDING) < min(course_indices)
    assert min(ids.index(block_id) for block_id in ids if by_id[block_id]["category"] == CATEGORY_BASIC) > max(course_indices)


def test_course_blocks_are_available_for_every_landing():
    """Набор блоков не фильтруется по типу лендинга и подставляет cta_url."""
    for cta_url in ("/s/first-tutor", "/s/second-tutor"):
        blocks = {block["id"]: block for block in landing_blocks(cta_url)}
        for block_id in COURSE_BLOCK_IDS:
            assert block_id in blocks, block_id
            assert f'href="{cta_url}"' in blocks[block_id]["content"], block_id


def test_course_blocks_markup_follows_default_page_layout():
    """Курсовые блоки повторяют раскладку секций шаблона и имеют уникальные якоря."""
    blocks = {block["id"]: block for block in landing_blocks("/s/tutor-id")}
    contents = {block_id: blocks[block_id]["content"] for block_id in COURSE_BLOCK_IDS}

    anchors = [f'id="{block_id}"' for block_id in COURSE_BLOCK_IDS]
    for block_id in COURSE_BLOCK_IDS:
        content = contents[block_id]
        assert anchors[COURSE_BLOCK_IDS.index(block_id)] in content
        assert f'aria-labelledby="{block_id}-title"' in content
        assert "data-lucide" not in content
        assert "<style" not in content
        assert "style=" not in content

    for block_id in ("course-about", "course-program", "course-pricing", "course-teacher"):
        assert "<svg" in contents[block_id], block_id

    about = contents["course-about"]
    assert "section__head" in about
    assert "section__lead" in about
    assert about.count('class="education__item"') == 4

    program = contents["course-program"]
    assert '<ol class="steps">' in program
    assert program.count('<li class="step">') == 5
    for class_name in ("step__icon", "step__title", "step__text"):
        assert program.count(class_name) >= 5

    pricing = contents["course-pricing"]
    assert 'class="pricing"' in pricing
    # Средняя карточка — популярная, с бейджем.
    plans = re.findall(r'<article class="plan[^"]*"', pricing)
    assert len(plans) == 3
    assert plans[1] == '<article class="plan plan--popular"'
    assert 'class="plan__badge"' in pricing

    teacher = contents["course-teacher"]
    assert 'class="about"' in teacher
    assert 'class="about__media"' in teacher
    assert "Фото преподавателя" in teacher
    assert "data-landing-image" not in teacher
    assert "section__text" in teacher
    assert "section__meta" in teacher

    reviews = contents["course-reviews"]
    assert 'class="reviews"' in reviews
    assert reviews.count('<figure class="review">') == 3
    for class_name in (
        "review__quote",
        "review__author",
        "review__avatar",
        "review__name",
        "review__result",
    ):
        assert reviews.count(class_name) >= 3


def test_course_blocks_cta_links_to_tutor_public_page():
    """CTA есть в каждом курсовом блоке, в тарифах — в каждой карточке."""
    blocks = {block["id"]: block for block in landing_blocks("/s/tutor-id")}

    for block_id in COURSE_BLOCK_IDS:
        assert 'href="/s/tutor-id"' in blocks[block_id]["content"], block_id
    assert blocks["course-pricing"]["content"].count('href="/s/tutor-id"') == 3


@pytest.mark.parametrize(
    ("block_id", "markers"),
    [
        ("course-about", ("id=\"course-about\"", "education__item", "Записаться на курс")),
        ("course-program", ("id=\"course-program\"", "step__text", "Итоговый экзамен")),
        ("course-pricing", ("id=\"course-pricing\"", "plan--popular", "Тарифы участия")),
        ("course-teacher", ("id=\"course-teacher\"", "about__media", "Фото преподавателя")),
        ("course-reviews", ("id=\"course-reviews\"", "review__quote", "Отзывы о курсе")),
    ],
)
def test_course_block_round_trip_keeps_markup(client, owner, landing_root, block_id, markers):
    """Блок переживает сохранение через редактор: тело, JSON и draft.html."""
    editor = client.get("/tutor/landing/editor")
    editor_payload = _draft_payload(editor)
    blocks = {block["id"]: block for block in landing_blocks(f"/s/{owner}")}
    content = blocks[block_id]["content"]

    response = client.post(
        "/tutor/landing/draft",
        json={"html": content, "css": editor_payload["css"]},
    )
    assert response.status_code == 200

    payload = _draft_payload(client.get("/tutor/landing/editor"))
    assert 'href="/s/' + owner + '"' in payload["body"]
    draft = (landing_root / "main" / "draft.html").read_text(encoding="utf-8")
    for marker in markers:
        assert marker in payload["body"], marker
        assert marker in draft, marker
    assert f'href="/s/{owner}"' in draft


def test_course_blocks_round_trip_all_five(client, owner, landing_root):
    """Все пять блоков можно сохранить подряд и увидеть в черновике."""
    css = _draft_payload(client.get("/tutor/landing/editor"))["css"]
    blocks = landing_blocks(f"/s/{owner}")
    content = "\n".join(
        block["content"] for block in blocks if block["id"] in COURSE_BLOCK_IDS
    )

    response = client.post("/tutor/landing/draft", json={"html": content, "css": css})
    assert response.status_code == 200

    draft = LandingStorage(landing_root).read_draft_html()
    payload = _draft_payload(client.get("/tutor/landing/editor"))
    for block_id in COURSE_BLOCK_IDS:
        assert f'id="{block_id}"' in draft
        assert f'id="{block_id}"' in payload["body"]
    assert draft.count(f'href="/s/{owner}"') >= 7  # 5 блоков, в тарифах 3 ссылки


def test_cta_links_to_tutor_public_page():
    """CTA обложки, пакетов цен и записи ведут на страницу этого репетитора."""
    blocks = {block["id"]: block for block in landing_blocks("/s/tutor-id")}

    assert 'href="/s/tutor-id"' in blocks["hero"]["content"]
    assert "Записаться на бесплатное пробное" in blocks["hero"]["content"]
    assert blocks["price"]["content"].count('href="/s/tutor-id"') == 3
    assert 'href="/s/tutor-id"' in blocks["signup"]["content"]
    assert 'href="/s/tutor-id"' in blocks["button"]["content"]


def test_image_block_has_no_empty_src_and_opens_asset_manager():
    """Блок изображения не тащит `src=""` и помечен для выбора картинки."""
    image = {block["id"]: block for block in landing_blocks("/s/tutor-id")}["image"]

    assert 'src=""' not in image["content"]
    assert "data-landing-image" in image["content"]
    assert image["content"].startswith("<img")


def test_blocks_markup_has_no_source_indentation():
    """HTML блоков не начинается с отступов: GrapesJS парсит строку как есть."""
    for block in landing_blocks("/s/tutor-id"):
        assert block["content"] == block["content"].strip(), block["id"]
        assert not block["content"].startswith("\n"), block["id"]


# --------------------------------------------------------------------------
# Панель блоков в редакторе
# --------------------------------------------------------------------------


def test_editor_embeds_blocks_and_enables_click_insert(client, owner):
    """Редактор получает JSON блоков и включает вставку блока по клику."""
    response = client.get("/tutor/landing/editor")
    page = response.text

    assert 'id="landing-blocks"' in page
    assert "blockManager" in page
    assert "appendOnClick: true" in page
    # Блоки приходят из сервиса, а не зашиты в шаблон.
    assert "var blocks = JSON.parse(" in page

    blocks = _blocks_payload(response)
    assert [block["id"] for block in blocks][:3] == ["header", "hero", "price"]


def test_editor_blocks_use_tutor_cta_url(client, owner):
    """CTA в блоках ведёт на публичную страницу владельца, а не на заглушку."""
    blocks = _blocks_payload(client.get("/tutor/landing/editor"))
    by_id = {block["id"]: block for block in blocks}

    assert f'href="/s/{owner}"' in by_id["hero"]["content"]


def test_editor_opens_asset_manager_for_inserted_image(client, owner):
    """В JS редактора есть обработчик вставки блока изображения."""
    page = client.get("/tutor/landing/editor").text

    assert "function pickImage(component)" in page
    assert "component:add" in page
    assert "data-landing-image" in page
    assert "types: ['image']" in page


def test_editor_inserts_blocks_without_temp_id_suffix(client, owner):
    """Блок со своим `id` вставляется без суффикса `-2`.

    Встроенный `appendOnClick` в GrapesJS 0.23.9 парсит разметку во
    временный компонент и не убирает его id из реестра, поэтому первая
    секция получала `id="course-about-2"`. Редактор назначает блокам
    собственный обработчик вставки без временного разбора и при повторной
    вставке переносит ссылки `aria-labelledby` на новые уникальные id,
    не подменяя их обратно исходными.
    """
    page = client.get("/tutor/landing/editor").text

    assert "function appendBlock(block)" in page
    assert "block.set('onClick', appendBlock)" in page
    assert "editor.Blocks.getAll().forEach(" in page
    assert "function syncIdReferences(components, content)" in page
    assert "idUpdate" not in page
    assert "return droppable !== false" not in page
    assert "editor.setSelected(" not in page
    assert "editor.select(" in page


def _find_node_playwright() -> tuple[str, str] | None:
    """Ищет Node.js и установленный модуль Playwright.

    В CI браузерный рантайм может отсутствовать, поэтому тест с браузером
    пропускается, если Playwright не установлен. В окружении агента модуль
    лежит в `/opt/web-test/node_modules/playwright`.
    """
    node = shutil.which("node")
    if not node:
        return None
    candidates = [
        os.environ.get("PLAYWRIGHT_NODE_MODULE"),
        "/opt/web-test/node_modules/playwright",
        "playwright",
    ]
    for candidate in candidates:
        if not candidate:
            continue
        check = subprocess.run(
            [node, "-e", f"require({json.dumps(candidate)})"],
            capture_output=True,
            text=True,
        )
        if check.returncode == 0:
            return node, candidate
    return None


def _free_port() -> int:
    """Свободный локальный порт для временного стенда браузерного теста."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _wait_health(url: str, process: subprocess.Popen) -> None:
    """Ждёт готовности временного сервера и падает, если он завершился."""
    deadline = time.monotonic() + 15
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        if process.poll() is not None:
            output = process.stdout.read() if process.stdout else ""
            raise AssertionError(f"Временный сервер завершился: {output}")
        try:
            with urllib.request.urlopen(url, timeout=1) as response:
                if response.status == 200:
                    return
        except Exception as exc:  # noqa: BLE001 — ждём, пока сервер поднимется
            last_error = exc
        time.sleep(0.2)
    raise AssertionError(f"Сервер не ответил на {url}: {last_error}")


_BROWSER_REGRESSION_JS = r"""
const { chromium } = require(__PLAYWRIGHT_MODULE__);
const BASE_URL = __BASE_URL__;
const EMAIL = __EMAIL__;
const PASSWORD = __PASSWORD__;

function assert(condition, message) {
  if (!condition) {
    throw new Error(message);
  }
}

(async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    const page = await browser.newPage();
    await page.goto(`${BASE_URL}/tutor/login`);
    await page.fill('#login-email', EMAIL);
    await page.fill('#login-password', PASSWORD);
    await page.click('button[type="submit"]');
    await page.waitForLoadState('networkidle');

    async function openEditor() {
      await page.goto(`${BASE_URL}/tutor/landing/editor`);
      await page.waitForSelector('.gjs-pn-views .fa-th-large');
      await page.waitForTimeout(300);
      await page.click('.gjs-pn-views .fa-th-large');
      await page.waitForSelector('.gjs-block');
    }

    async function clickBlock(title) {
      await page.click(`.gjs-block[title="${title}"]`);
      await page.waitForTimeout(350);
    }

    async function saveDraft() {
      await Promise.all([
        page.waitForResponse((response) =>
          response.url().includes('/tutor/landing/draft') &&
          response.request().method() === 'POST'
        ),
        page.click('#landing-save'),
      ]);
      await page.waitForTimeout(350);
    }

    function canvasState() {
      const doc = document.querySelector('iframe').contentDocument;
      const about = doc.querySelector('#course-about');
      const program = doc.querySelector('#course-program');
      const reviews = doc.querySelector('#course-reviews');
      const columnText = Array.from(doc.querySelectorAll('p.section__text'))
        .filter((p) => p.textContent.trim() === 'Колонка 1')
        .pop();
      const column = columnText ? columnText.parentElement : null;
      const aboutSections = Array.from(
        doc.querySelectorAll('section[id^="course-about"]')
      ).map((section) => {
        const title = section.querySelector('.section__title');
        return {
          id: section.id,
          titleId: title ? title.id : null,
          labelledBy: section.getAttribute('aria-labelledby'),
        };
      });
      const allIds = Array.from(doc.querySelectorAll('[id]'))
        .map((el) => el.id);
      const duplicateIds = allIds.filter(
        (id, index) => allIds.indexOf(id) !== index
      );
      const aboutCount = aboutSections.length;
      const programCount = doc.querySelectorAll('section#course-program').length;
      return {
        aboutId: about ? about.id : null,
        aboutCount,
        aboutSections,
        duplicateIds,
        programId: program ? program.id : null,
        programCount,
        programInPhrasing: !!(program && program.closest('p, a')),
        aboutNextIsProgram: !!(about && program && about.nextElementSibling === program),
        reviewsId: reviews ? reviews.id : null,
        reviewsInColumn: !!(reviews && column && reviews.parentElement === column),
        invalidNesting: doc.querySelectorAll('p section, a section').length,
      };
    }

    // Выбираем CTA внутри <p> и вставляем следующую секцию: она не должна
    // оказаться внутри абзаца или ссылки.
    await openEditor();
    await clickBlock('О курсе');
    let state = await page.evaluate(canvasState);
    assert(state.aboutId === 'course-about', `О курсе получил id ${state.aboutId}`);

    await page.evaluate(() => {
      const doc = document.querySelector('iframe').contentDocument;
      const cta = doc.querySelector('#course-about a[href^="/s/"]');
      if (!cta) {
        throw new Error('CTA не найден в блоке «О курсе»');
      }
      const rect = cta.getBoundingClientRect();
      const view = doc.defaultView;
      for (const type of ['mousedown', 'mouseup', 'click']) {
        cta.dispatchEvent(new view.MouseEvent(type, {
          bubbles: true,
          cancelable: true,
          view,
          button: 0,
          clientX: rect.x + rect.width / 2,
          clientY: rect.y + rect.height / 2,
        }));
      }
    });
    await page.waitForTimeout(300);
    await clickBlock('Программа курса');
    state = await page.evaluate(canvasState);
    assert(state.programId === 'course-program', `Программа курса получила id ${state.programId}`);
    assert(!state.programInPhrasing, 'Секция вставлена внутрь <p>/<a>');
    assert(state.invalidNesting === 0, 'В документе есть <p><section> или <a><section>');
    assert(state.aboutNextIsProgram, 'Секция не встала после выбранного блока');

    await saveDraft();
    await openEditor();
    state = await page.evaluate(canvasState);
    assert(state.aboutId === 'course-about', `После перезагрузки id «О курсе» = ${state.aboutId}`);
    assert(state.programId === 'course-program', `После перезагрузки id «Программа курса» = ${state.programId}`);
    assert(!state.programInPhrasing && state.invalidNesting === 0, 'После перезагрузки структура абзаца изменилась');
    assert(state.aboutNextIsProgram, 'После перезагрузки порядок секций изменился');

    // Выбираем контейнер колонки и вставляем блок внутрь неё.
    await clickBlock('2 колонки');
    await page.evaluate(() => {
      const doc = document.querySelector('iframe').contentDocument;
      const paragraphs = Array.from(doc.querySelectorAll('p.section__text'))
        .filter((p) => p.textContent.trim() === 'Колонка 1');
      const columnText = paragraphs[paragraphs.length - 1];
      if (!columnText) {
        throw new Error('Колонка 1 не найдена');
      }
      const column = columnText.parentElement;
      const rect = column.getBoundingClientRect();
      const view = doc.defaultView;
      for (const type of ['mousedown', 'mouseup', 'click']) {
        column.dispatchEvent(new view.MouseEvent(type, {
          bubbles: true,
          cancelable: true,
          view,
          button: 0,
          clientX: rect.x + rect.width / 2,
          clientY: rect.y + rect.height / 2,
        }));
      }
    });
    await page.waitForTimeout(300);
    await clickBlock('Отзывы о курсе');
    state = await page.evaluate(canvasState);
    assert(state.reviewsId === 'course-reviews', `Отзывы о курсе получили id ${state.reviewsId}`);
    assert(state.reviewsInColumn, 'Блок не вставлен внутрь выбранной колонки');
    assert(state.invalidNesting === 0, 'Есть недопустимое вложение секции');

    await saveDraft();
    await openEditor();
    state = await page.evaluate(canvasState);
    assert(state.programId === 'course-program', 'Программа курса пропала после перезагрузки');
    assert(state.reviewsId === 'course-reviews', 'Отзывы о курсе пропали после перезагрузки');
    assert(state.reviewsInColumn, 'После перезагрузки блок не внутри колонки');
    assert(state.invalidNesting === 0, 'После перезагрузки есть недопустимое вложение');

    // Повторная вставка блока с тем же id в другое место: GrapesJS
    // назначает копии уникальные id, а ссылки aria-labelledby должны
    // указывать на заголовок именно этой копии.
    await page.evaluate(() => {
      const doc = document.querySelector('iframe').contentDocument;
      const title = doc.querySelector('.hero__title') || doc.querySelector('h1');
      if (!title) {
        throw new Error('Заголовок hero не найден');
      }
      const rect = title.getBoundingClientRect();
      const view = doc.defaultView;
      for (const type of ['mousedown', 'mouseup', 'click']) {
        title.dispatchEvent(new view.MouseEvent(type, {
          bubbles: true,
          cancelable: true,
          view,
          button: 0,
          clientX: rect.x + rect.width / 2,
          clientY: rect.y + rect.height / 2,
        }));
      }
    });
    await page.waitForTimeout(300);
    await clickBlock('О курсе');
    state = await page.evaluate(canvasState);
    assert(state.aboutCount === 2, `Ожидалось две секции «О курсе», найдено ${state.aboutCount}`);
    assert(
      state.duplicateIds.length === 0,
      `В документе есть дублирующиеся id: ${JSON.stringify(state.duplicateIds)}`
    );
    const originalAbout = state.aboutSections.find(
      (section) => section.id === 'course-about'
    );
    const copyAbout = state.aboutSections.find(
      (section) => section.id !== 'course-about'
    );
    assert(originalAbout, 'Исходная секция «О курсе» потеряна');
    assert(copyAbout, 'Не найдена копия «О курсе» с уникальным id');
    assert(copyAbout.id && copyAbout.id !== originalAbout.id, `Копия получила id ${copyAbout.id}`);
    assert(
      copyAbout.titleId && copyAbout.titleId !== originalAbout.titleId,
      `Заголовок копии получил неуникальный id ${copyAbout.titleId}`
    );
    assert(
      originalAbout.labelledBy === originalAbout.titleId,
      `aria-labelledby исходной секции ${originalAbout.labelledBy} не указывает на ${originalAbout.titleId}`
    );
    assert(
      copyAbout.labelledBy === copyAbout.titleId,
      `aria-labelledby копии ${copyAbout.labelledBy} не указывает на ${copyAbout.titleId}`
    );

    const copyId = copyAbout.id;
    // Независимое оформление копии через addStyle не должно менять
    // исходную секцию (у обеих копий разные id и разные CSS-правила).
    let styleState = await page.evaluate((copyId) => {
      const editor = window.grapesjs.editors[0];
      const copy = editor.getWrapper().find(`#${copyId}`)[0];
      if (!copy) {
        throw new Error(`Копия #${copyId} не найдена в реестре GrapesJS`);
      }
      editor.Css.setRule(`#${copyId}`, {
        'background-color': 'rgb(12, 34, 56)',
      });
      return { css: editor.getCss() };
    }, copyId);
    await page.waitForTimeout(200);
    styleState = await page.evaluate((copyId) => {
      const editor = window.grapesjs.editors[0];
      const doc = document.querySelector('iframe').contentDocument;
      const view = doc.defaultView;
      const originalEl = doc.querySelector('#course-about');
      const copyEl = doc.querySelector(`#${copyId}`);
      return {
        originalBackground: view.getComputedStyle(originalEl).backgroundColor,
        copyBackground: view.getComputedStyle(copyEl).backgroundColor,
        css: editor.getCss(),
      };
    }, copyId);
    assert(
      styleState.copyBackground === 'rgb(12, 34, 56)',
      `Оформление копии не применилось: ${styleState.copyBackground}, css: ${styleState.css.slice(-500)}`
    );
    assert(
      styleState.originalBackground !== 'rgb(12, 34, 56)',
      `Оформление копии задело исходную секцию: ${styleState.originalBackground}`
    );
    assert(
      styleState.css.includes(`#${copyId}`),
      'В CSS редактора нет правила для id копии'
    );

    await saveDraft();
    await openEditor();
    state = await page.evaluate(canvasState);
    assert(state.aboutCount === 2, 'После сохранения пропала одна из копий «О курсе»');
    assert(
      state.duplicateIds.length === 0,
      `После сохранения есть дублирующиеся id: ${JSON.stringify(state.duplicateIds)}`
    );
    const reloadedOriginal = state.aboutSections.find(
      (section) => section.id === 'course-about'
    );
    const reloadedCopy = state.aboutSections.find(
      (section) => section.id === copyId
    );
    assert(reloadedOriginal && reloadedCopy, 'После перезагрузки id копий изменились');
    assert(
      reloadedOriginal.labelledBy === reloadedOriginal.titleId,
      'После перезагрузки aria-labelledby исходной секции сломана'
    );
    assert(
      reloadedCopy.labelledBy === reloadedCopy.titleId,
      'После перезагрузки aria-labelledby копии сломана'
    );
    styleState = await page.evaluate((copyId) => {
      const doc = document.querySelector('iframe').contentDocument;
      const view = doc.defaultView;
      const originalEl = doc.querySelector('#course-about');
      const copyEl = doc.querySelector(`#${copyId}`);
      return {
        originalBackground: view.getComputedStyle(originalEl).backgroundColor,
        copyBackground: view.getComputedStyle(copyEl).backgroundColor,
      };
    }, copyId);
    assert(
      styleState.copyBackground === 'rgb(12, 34, 56)',
      'После перезагрузки оформление копии потерялось'
    );
    assert(
      styleState.originalBackground !== 'rgb(12, 34, 56)',
      'После перезагрузки исходная секция получила стиль копии'
    );

    // Удаление копии не должно удалять исходную секцию и её запись в
    // реестре компонентов GrapesJS.
    const removalState = await page.evaluate((copyId) => {
      const editor = window.grapesjs.editors[0];
      const copy = editor.getWrapper().find(`#${copyId}`)[0];
      if (!copy) {
        throw new Error(`Копия #${copyId} не найдена перед удалением`);
      }
      copy.remove();
      const doc = document.querySelector('iframe').contentDocument;
      const originalEl = doc.querySelector('#course-about');
      const title = originalEl ? originalEl.querySelector('.section__title') : null;
      return {
        originalExists: !!originalEl,
        copyExists: !!doc.querySelector(`#${copyId}`),
        registryOriginal: editor.getWrapper().find('#course-about').length,
        registryCopy: editor.getWrapper().find(`#${copyId}`).length,
        originalTitleId: title ? title.id : null,
        originalLabelledBy: originalEl ? originalEl.getAttribute('aria-labelledby') : null,
      };
    }, copyId);
    assert(removalState.originalExists, 'Удаление копии удалило исходную секцию из DOM');
    assert(!removalState.copyExists, 'Копия осталась в DOM после удаления');
    assert(
      removalState.registryOriginal === 1,
      `В реестре GrapesJS ${removalState.registryOriginal} исходных секций вместо 1`
    );
    assert(
      removalState.registryCopy === 0,
      'В реестре GrapesJS осталась удалённая копия'
    );
    assert(
      removalState.originalTitleId === 'course-about-title',
      `У исходной секции сломали id заголовка: ${removalState.originalTitleId}`
    );
    assert(
      removalState.originalLabelledBy === 'course-about-title',
      `У исходной секции сломали aria-labelledby: ${removalState.originalLabelledBy}`
    );

    await saveDraft();
    await openEditor();
    state = await page.evaluate(canvasState);
    assert(state.aboutCount === 1, `После удаления копии осталось ${state.aboutCount} секций «О курсе»`);
    assert(
      state.aboutSections[0] && state.aboutSections[0].id === 'course-about',
      'После удаления копии исходная секция не сохранилась'
    );
    assert(
      state.aboutSections[0].labelledBy === state.aboutSections[0].titleId,
      'После удаления копии сломана aria-labelledby исходной секции'
    );

    // Выбранное изображение с `droppable: 0` не должно быть контейнером:
    // блок встаёт после него, а не внутрь <img>.
    await page.evaluate(() => {
      const editor = window.grapesjs.editors[0];
      editor.getWrapper().append(
        '<img id="test-photo" alt="Тестовое фото" ' +
        'src="data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw==" ' +
        'style="display:block;width:100px;height:100px">'
      );
      const doc = document.querySelector('iframe').contentDocument;
      const img = doc.querySelector('#test-photo');
      if (!img) {
        throw new Error('Тестовое изображение не добавлено');
      }
      img.scrollIntoView({ block: 'center' });
      const rect = img.getBoundingClientRect();
      const view = doc.defaultView;
      for (const type of ['mousedown', 'mouseup', 'click']) {
        img.dispatchEvent(new view.MouseEvent(type, {
          bubbles: true,
          cancelable: true,
          view,
          button: 0,
          clientX: rect.x + rect.width / 2,
          clientY: rect.y + rect.height / 2,
        }));
      }
    });
    await page.waitForTimeout(300);
    const selectedImage = await page.evaluate(() => {
      const editor = window.grapesjs.editors[0];
      const selected = editor.getSelected();
      return {
        tagName: selected ? selected.get('tagName') : null,
        droppable: selected ? selected.get('droppable') : null,
      };
    });
    assert(
      selectedImage.tagName &&
      String(selectedImage.tagName).toUpperCase() === 'IMG',
      `Перед вставкой выбрано не изображение: ${selectedImage.tagName}`
    );
    assert(
      selectedImage.droppable === 0,
      `У image ожидалось droppable: 0, получено ${selectedImage.droppable}`
    );
    await clickBlock('Тарифы участия');
    const imageState = await page.evaluate(() => {
      const doc = document.querySelector('iframe').contentDocument;
      const img = doc.querySelector('#test-photo');
      const pricing = doc.querySelector('#course-pricing');
      return {
        imgExists: !!img,
        pricingExists: !!pricing,
        pricingInsideImg: !!(img && img.querySelector('section')),
        pricingClosestImg: !!(pricing && pricing.closest('img')),
        pricingAfterImg: !!(img && pricing && img.nextElementSibling === pricing),
      };
    });
    assert(imageState.imgExists, 'Тестовое изображение пропало');
    assert(imageState.pricingExists, 'Блок «Тарифы участия» не вставлен');
    assert(
      !imageState.pricingInsideImg && !imageState.pricingClosestImg,
      'Секция вставлена внутрь <img>'
    );
    assert(
      imageState.pricingAfterImg,
      'Секция не встала сразу после выбранного изображения'
    );

    console.log(JSON.stringify({ state, imageState }));
  } finally {
    await browser.close();
  }
})().catch((error) => {
  console.error(error && error.stack ? error.stack : error);
  process.exit(1);
});
"""


def test_editor_browser_insert_after_cta_and_into_column(tmp_path):
    """Браузерная регрессия вставки курсовых блоков в GrapesJS.

    Выбор ссылки CTA внутри `<p>` не должен приводить к вставке `<section>`
    внутрь абзаца: цель ищется по цепочке выбранный → родитель → обёртка,
    а строчные контейнеры отклоняются. Выбранная колонка при этом принимает
    блок внутрь себя. Повторная вставка блока с тем же id получает
    уникальные id, а `aria-labelledby` копии переводится на её заголовок:
    оформление, удаление и сохранение копий не задевают исходную секцию.
    Выбранное изображение с `droppable: 0` не становится контейнером —
    блок вставляется после него, а не внутрь `<img>`.
    """
    playwright = _find_node_playwright()
    if playwright is None:
        pytest.skip("Node.js Playwright недоступен — браузерный тест пропущен")
    node, playwright_module = playwright

    repo_root = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    env.update(
        {
            "DATABASE_URL": f"sqlite:///{tmp_path / 'browser.db'}",
            "LANDING_ROOT": str(tmp_path / "landing"),
            "SINGLE_MODE": "true",
            "TZ": "Europe/Ulyanovsk",
            "SMTP_HOST": "",
            "SMTP_REPLY_TO": "",
            "GOOGLE_CLIENT_ID": "",
            "GOOGLE_CLIENT_SECRET": "",
        }
    )
    if Path("/opt/ms-playwright").exists():
        env.setdefault("PLAYWRIGHT_BROWSERS_PATH", "/opt/ms-playwright")

    seed = (
        "import app.models\n"
        "from decimal import Decimal\n"
        "from app.database import Base, SessionLocal, engine\n"
        "from app.tutor.models.tutor import Tutor\n"
        "from app.tutor.services.password_hasher import PasswordHasher\n"
        "Base.metadata.create_all(bind=engine)\n"
        "with SessionLocal() as session:\n"
        f"    session.add(Tutor(name='Анна Иванова', email={EMAIL!r}, "
        f"password_hash=PasswordHasher().hash({PASSWORD!r}), "
        "timezone='UTC', subject='математике', about='Готовлю к экзаменам.', "
        "experience='8 лет', hourly_rate=Decimal('1200'), "
        "phone='+7 (999) 123-45-67'))\n"
        "    session.commit()\n"
    )
    seeded = subprocess.run(
        [sys.executable, "-c", seed],
        cwd=repo_root,
        env=env,
        capture_output=True,
        text=True,
    )
    assert seeded.returncode == 0, seeded.stderr

    port = _free_port()
    base_url = f"http://127.0.0.1:{port}"
    server = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        cwd=repo_root,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        _wait_health(f"{base_url}/health", server)
        script = tmp_path / "browser_regression.js"
        script.write_text(
            _BROWSER_REGRESSION_JS
            .replace("__PLAYWRIGHT_MODULE__", json.dumps(playwright_module))
            .replace("__BASE_URL__", json.dumps(base_url))
            .replace("__EMAIL__", json.dumps(EMAIL))
            .replace("__PASSWORD__", json.dumps(PASSWORD)),
            encoding="utf-8",
        )
        run = subprocess.run(
            [node, str(script)],
            cwd=repo_root,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert run.returncode == 0, (
            f"Браузерный сценарий упал:\n{run.stdout}\n{run.stderr}"
        )
    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait()


def test_image_marker_is_checked_by_presence_not_truthiness(client, owner):
    """Маркер ищется по наличию ключа, а не по истинности значения.

    Атрибут объявлен без значения (`data-landing-image`), поэтому в
    `getAttributes()` он приходит пустой строкой — ложью. Проверка
    `!attributes['data-landing-image']` молча пропускала вставку: блок
    добавлялся, но Asset Manager не открывался.
    """
    page = client.get("/tutor/landing/editor").text

    assert "hasOwnProperty.call(" in page
    assert "'data-landing-image'" in page
    assert "!attributes['data-landing-image']" not in page


def test_cancelled_image_pick_removes_empty_component(client, owner):
    """Закрытие Asset Manager без выбора убирает пустую картинку.

    Компонент `<img>` без `src` GrapesJS рисует data-URI-заглушкой; если
    её не убрать, заглушка попадёт в сохранённый `draft.html`.
    """
    page = client.get("/tutor/landing/editor").text

    assert "asset:close" in page
    assert "component.remove()" in page


# --------------------------------------------------------------------------
# Подписи в русской локали
# --------------------------------------------------------------------------


def test_locale_has_labels_for_every_block():
    """У каждого блока и категории есть русская подпись в локали."""
    locale = (VENDOR_DIR / "i18n-ru.js").read_text(encoding="utf-8")
    labels = _locale_section(locale, "labels")
    categories = _locale_section(locale, "categories")

    for block in landing_blocks("/s/tutor-id"):
        assert block["id"] in labels, f"нет подписи блока {block['id']}"
    for category in BLOCK_CATEGORIES:
        assert category in categories, f"нет подписи категории {category}"


def test_locale_has_russian_course_block_labels():
    """Курсовые блоки и категория подписаны по-русски, без английских значений."""
    locale = (VENDOR_DIR / "i18n-ru.js").read_text(encoding="utf-8")
    labels = _locale_section(locale, "labels")
    categories = _locale_section(locale, "categories")

    assert {block_id: labels[block_id] for block_id in COURSE_BLOCK_IDS} == {
        "course-about": "О курсе",
        "course-program": "Программа курса",
        "course-pricing": "Тарифы участия",
        "course-teacher": "О преподавателе",
        "course-reviews": "Отзывы о курсе",
    }
    assert categories[CATEGORY_COURSE] == "Курсовые блоки"


def _locale_section(locale: str, name: str) -> dict[str, str]:
    """Плоская секция `blockManager.<name>` из файла локали.

    Файл — обычный скрипт, а не JSON (в нём комментарии), поэтому секция
    вырезается регуляркой и разбирается как пары `ключ: 'значение'`.
    """
    match = re.search(
        rf"{name}:\s*\{{(.*?)\}}",
        locale,
        re.DOTALL,
    )
    assert match is not None, name
    pairs = re.findall(r"['\"]?([\w-]+)['\"]?\s*:\s*'([^']*)'", match.group(1))
    return dict(pairs)
