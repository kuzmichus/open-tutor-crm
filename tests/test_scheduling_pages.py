"""Страницы «Составление расписания»: список, карточка, партиалы, доступ."""

import re

import pytest

PASSWORD = "Секретный-Пароль-1"


@pytest.fixture()
def owner(client, tutor_factory):
    """Репетитор, вошедший в клиент; возвращает его id."""
    tutor_id = tutor_factory(email="schedules-pages@example.com", password=PASSWORD)
    client.post(
        "/tutor/login",
        data={"email": "schedules-pages@example.com", "password": PASSWORD},
        follow_redirects=False,
    )
    return tutor_id


def _create_draft(client, name="Черновик ОГЭ", **overrides):
    """Создаёт черновик формой; возвращает ответ."""
    data = {
        "name": name,
        "min_members": "2",
        "max_members": "4",
        "duration_min": "60",
        "lessons_per_week": "2",
    }
    data.update(overrides)
    return client.post("/tutor/schedules", data=data, headers={"HX-Request": "true"})


def _draft_id_by_name(name):
    """id последнего черновика с таким названием (тесты в одной сессии)."""
    from app.database import SessionLocal
    from app.scheduling.models.schedule_draft import ScheduleDraft

    with SessionLocal() as db:
        return (
            db.query(ScheduleDraft)
            .filter_by(name=name)
            .order_by(ScheduleDraft.created_at.desc())
            .first()
            .id
        )


# --------------------------------------------------------------------------
# Доступ и страница списка
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "url"),
    [
        ("get", "/tutor/schedules"),
        ("get", "/tutor/schedules/list"),
        ("get", "/tutor/schedules/new"),
        ("post", "/tutor/schedules"),
    ],
)
def test_schedules_require_login(client, method, url):
    """Без сессии — редирект на вход, разметка расписания не отдаётся."""
    response = getattr(client, method)(url, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/tutor/login"


def test_schedules_page_renders_header_and_button(owner, client):
    response = client.get("/tutor/schedules")
    assert response.status_code == 200
    assert "<h1>Составление расписания</h1>" in response.text
    assert "Черновики подбора окон" in response.text
    assert "Новый черновик" in response.text
    # Открытие модалки — ссылкой: без JS работает переход по href.
    assert 'href="/tutor/schedules/new"' in response.text
    assert 'hx-get="/tutor/schedules/new"' in response.text
    assert 'id="modal"' in response.text


def test_schedules_page_marks_sidebar_item_active(owner, client):
    """Активный пункт сайдбара — «Составление расписания»."""
    page = client.get("/tutor/schedules").text
    start = page.index('<aside class="sidebar"')
    sidebar_html = page[start : page.index("</aside>", start)]
    # Ссылка пункта: подпись, иконка и активное состояние — у неё самой,
    # а не где-то в сайдбаре.
    link_start = sidebar_html.index('href="/tutor/schedules"')
    link = sidebar_html[link_start : sidebar_html.index("</a>", link_start)]
    assert 'class="nav-item nav-item--active"' in link
    assert 'aria-current="page"' in link
    assert 'data-lucide="calendar-cog"' in link
    assert "Составление расписания" in link


def test_schedules_sidebar_item_stands_after_lessons(owner, client):
    """Пункт стоит после «Уроков» и до «Финансов», в группе с уроками."""
    page = client.get("/tutor/schedules").text
    start = page.index('<aside class="sidebar"')
    sidebar_html = page[start : page.index("</aside>", start)]

    lessons = sidebar_html.index('href="/tutor/lessons"')
    schedules = sidebar_html.index('href="/tutor/schedules"')
    finance = sidebar_html.index('href="/tutor/finance"')
    assert lessons < schedules < finance
    # Между «Уроками» и «Составлением расписания» нет разделителя: это
    # одна группа меню.
    between = sidebar_html[lessons:schedules]
    assert "nav-divider" not in between


def test_schedules_page_empty_state(owner, client):
    """Пустой список — пояснение, а не ошибка."""
    response = client.get("/tutor/schedules")
    assert response.status_code == 200
    assert "Черновиков пока нет" in response.text


def test_scheduling_page_loads_its_script(owner, client):
    """Страница подключает scheduling.js до alpine.min.js (блок head)."""
    page = client.get("/tutor/schedules").text
    script_pos = page.index("static/scheduling.js")
    alpine_pos = page.index("static/alpine.min.js")
    assert script_pos < alpine_pos


def test_catalog_checkboxes_work_without_scripts(
    owner, client, student_factory
):
    """Без JS каждая строка каталога — флажок с позицией по умолчанию.

    Форма каталога — обычный POST: значение `slot` уже стоит в разметке,
    поэтому отметка N флажков отправляет N слотов без всяких скриптов.
    """
    _create_draft(
        client, name="Каталог без JS", min_members="1", lessons_per_week="2"
    )
    from app.database import SessionLocal
    from app.scheduling.models.schedule_draft import ScheduleDraft
    from app.scheduling.models.schedule_draft_member import ScheduleDraftMember

    student_id = student_factory(tutor_id=owner)
    with SessionLocal() as db:
        draft_id = (
            db.query(ScheduleDraft).filter_by(name="Каталог без JS").one().id
        )
    client.post(
        f"/tutor/schedules/{draft_id}/members",
        data={"student_id": student_id},
        headers={"HX-Request": "true"},
    )
    with SessionLocal() as db:
        member_id = (
            db.query(ScheduleDraftMember).filter_by(draft_id=draft_id).one().id
        )
    for weekday in (0, 2):
        client.post(
            f"/tutor/schedules/{draft_id}/members/{member_id}/intervals",
            data={"weekday": str(weekday), "start": "18:00", "end": "19:00"},
            headers={"HX-Request": "true"},
        )

    page = client.get(f"/tutor/schedules/{draft_id}/windows?run=1").text

    assert f'action="/tutor/schedules/{draft_id}/create-lessons"' in page
    assert 'name="slot" value="0:1080"' in page
    assert 'name="slot" value="2:1080"' in page
    # Подписи строк — время занятия, а не «сырые» минуты.
    assert "Пн, 18:00–19:00" in page
    assert "Ср, 18:00–19:00" in page


# --------------------------------------------------------------------------
# Карточки списка и партиал сетки
# --------------------------------------------------------------------------


def test_card_shows_name_params_and_members(owner, client):
    _create_draft(client, name="ОГЭ-подготовка")
    response = client.get("/tutor/schedules")
    assert "ОГЭ-подготовка" in response.text
    assert "60 мин · 2 р/нед · мин. 2–макс. 4" in response.text
    assert "0 учеников (мин. 2, макс. 4)" in response.text
    # Карточка кликабельна, меню двухшагового удаления на месте.
    assert 'href="/tutor/schedules/' in response.text
    assert "Точно удалить? Состав и интервалы тоже удалятся" in response.text


def test_card_menu_has_edit_item(owner, client):
    """Меню карточки: «Редактировать» открывает модалку, «Удалить» — рядом.

    Редактирование доступно прямо из списка: иначе из списка его не
    вызвать, не заходя в карточку черновика.
    """
    _create_draft(client, name="Правка из меню")
    draft_id = _draft_id_by_name("Правка из меню")
    page = client.get("/tutor/schedules").text

    menu = page[page.index('role="menu"') :]
    assert "Редактировать" in menu
    assert f'href="/tutor/schedules/{draft_id}/edit"' in menu
    assert f'hx-get="/tutor/schedules/{draft_id}/edit"' in menu
    assert "Удалить" in menu
    # Пункт редактирования стоит до удаления: опасное действие — последним.
    assert menu.index("Редактировать") < menu.index("Удалить")


def test_list_partial_returns_cards(owner, client):
    _create_draft(client, name="Из партиала")
    response = client.get("/tutor/schedules/list")
    assert response.status_code == 200
    assert "Из партиала" in response.text


def test_list_partial_empty_state(owner, client):
    response = client.get("/tutor/schedules/list")
    assert response.status_code == 200
    assert "Черновиков пока нет" in response.text


def test_grid_hides_foreign_drafts(owner, client, tutor_factory):
    """Чужие черновики в сетке не видны."""
    _create_draft(client, name="Мой черновик")
    other_tutor = tutor_factory(email="schedules-other@example.com")
    from app.database import SessionLocal
    from app.scheduling.models.schedule_draft import ScheduleDraft

    with SessionLocal() as db:
        db.add(
            ScheduleDraft(
                tutor_id=other_tutor,
                name="Чужой черновик",
                min_members=2,
                max_members=4,
                duration_min=60,
                lessons_per_week=2,
            )
        )
        db.commit()

    response = client.get("/tutor/schedules")
    assert "Мой черновик" in response.text
    assert "Чужой черновик" not in response.text


# --------------------------------------------------------------------------
# Модалка создания и карточка черновика
# --------------------------------------------------------------------------


def test_new_draft_modal_prefers_profile_duration(owner, client):
    """Поле «Длительность» предзаполняется дефолтом профиля (60 мин)."""
    response = client.get("/tutor/schedules/new")
    assert response.status_code == 200
    assert "Новый черновик" in response.text
    assert 'value="60"' in response.text or ">60 мин<" in response.text


def test_draft_page_renders_members_panel(owner, client):
    response = _create_draft(client, name="Карточный черновик")
    assert response.headers["HX-Trigger"] == "schedule-saved"

    from app.database import SessionLocal
    from app.scheduling.models.schedule_draft import ScheduleDraft

    with SessionLocal() as db:
        draft_id = db.query(ScheduleDraft).filter_by(name="Карточный черновик").one().id

    page = client.get(f"/tutor/schedules/{draft_id}")
    assert page.status_code == 200
    assert "Карточный черновик" in page.text
    assert "Ученики" in page.text
    # Панель одна: отдельного общего списка интервалов больше нет.
    assert 'id="draft-members"' in page.text
    assert 'id="draft-intervals"' not in page.text
    # Пустое состояние панели состава — блок удаления пустого черновика.
    assert "В черновике нет учеников. Добавьте ученика или удалите черновик." in page.text
    assert "Удалить пустой черновик" in page.text
    # Кнопка редактирования и двухшаговое удаление на месте.
    assert f'hx-get="/tutor/schedules/{draft_id}/edit"' in page.text
    assert f'action="/tutor/schedules/{draft_id}/delete"' in page.text
    # Предупреждение о каскаде — всегда (состав мог измениться с момента
    # отрисовки страницы, поэтому условие по нему нечестно).
    assert "Точно удалить? Состав и интервалы тоже удалятся" in page.text


def test_draft_page_back_link(owner, client):
    response = _create_draft(client, name="С обратной ссылкой")
    from app.database import SessionLocal
    from app.scheduling.models.schedule_draft import ScheduleDraft

    with SessionLocal() as db:
        draft_id = (
            db.query(ScheduleDraft).filter_by(name="С обратной ссылкой").one().id
        )

    page = client.get(f"/tutor/schedules/{draft_id}")
    assert 'href="/tutor/schedules"' in page.text


def test_members_partial_renders_panel(owner, client, student_factory):
    student_id = student_factory(tutor_id=owner, first_name="Партиальный")
    response = _create_draft(client, name="С партиалом состава")
    from app.database import SessionLocal
    from app.scheduling.models.schedule_draft import ScheduleDraft

    with SessionLocal() as db:
        draft_id = (
            db.query(ScheduleDraft).filter_by(name="С партиалом состава").one().id
        )

    # Добавляем ученика мгновенным действием.
    added = client.post(
        f"/tutor/schedules/{draft_id}/members",
        data={"student_id": student_id},
        headers={"HX-Request": "true"},
    )
    assert added.status_code == 200
    assert "Партиальный" in added.text
    assert "1 ученик (мин. 2, макс. 4)" in added.text

    # GET-партиал панели отдаёт тот же список.
    partial = client.get(f"/tutor/schedules/{draft_id}/members")
    assert partial.status_code == 200
    assert "Партиальный" in partial.text


def test_member_row_keeps_remove_button_in_head(owner, client, student_factory):
    """Имя и «Убрать» живут в одной шапке строки участника.

    Строка участника — flex-колонка (под ней интервалы на всю ширину),
    поэтому у `.schedule-row__main` `flex-basis` работал бы как высота и
    отрывал кнопку удаления от имени пустотой. Шапка `.schedule-member__head`
    — отдельный flex-row контейнер, и оба элемента обязаны быть внутри него.
    """
    student_id = student_factory(tutor_id=owner, first_name="Шапочный")
    response = _create_draft(client, name="Шапка строки участника")
    assert response.status_code == 200
    from app.database import SessionLocal
    from app.scheduling.models.schedule_draft import ScheduleDraft
    from app.scheduling.models.schedule_draft_member import ScheduleDraftMember

    with SessionLocal() as db:
        draft_id = (
            db.query(ScheduleDraft).filter_by(name="Шапка строки участника").one().id
        )

    client.post(
        f"/tutor/schedules/{draft_id}/members",
        data={"student_id": student_id},
        headers={"HX-Request": "true"},
    )
    with SessionLocal() as db:
        member_id = (
            db.query(ScheduleDraftMember).filter_by(draft_id=draft_id).one().id
        )

    page = client.get(f"/tutor/schedules/{draft_id}").text
    head = re.search(
        r'<div class="schedule-member__head">(.*?)</div>\s*<div id="member-intervals-',
        page,
        flags=re.S,
    )
    assert head, "у строки участника нет шапки .schedule-member__head"
    assert "Шапочный" in head.group(1)
    assert "Убрать" in head.group(1)
    assert f"/members/{member_id}/delete" in head.group(1)


def test_members_partial_empty_state(owner, client):
    response = _create_draft(client, name="Пустой состав")
    from app.database import SessionLocal
    from app.scheduling.models.schedule_draft import ScheduleDraft

    with SessionLocal() as db:
        draft_id = db.query(ScheduleDraft).filter_by(name="Пустой состав").one().id

    partial = client.get(f"/tutor/schedules/{draft_id}/members")
    assert "В черновике нет учеников. Добавьте ученика или удалите черновик." in partial.text


def test_intervals_partial_renders_panel(owner, client, student_factory):
    response = _create_draft(client, name="С партиалом интервалов")
    from app.database import SessionLocal
    from app.scheduling.models.schedule_draft import ScheduleDraft
    from app.scheduling.models.schedule_draft_member import ScheduleDraftMember

    student_id = student_factory(tutor_id=owner)
    with SessionLocal() as db:
        draft_id = (
            db.query(ScheduleDraft)
            .filter_by(name="С партиалом интервалов")
            .one()
            .id
        )
    client.post(
        f"/tutor/schedules/{draft_id}/members",
        data={"student_id": student_id},
        headers={"HX-Request": "true"},
    )
    with SessionLocal() as db:
        member_id = (
            db.query(ScheduleDraftMember).filter_by(draft_id=draft_id).one().id
        )

    added = client.post(
        f"/tutor/schedules/{draft_id}/members/{member_id}/intervals",
        data={"weekday": "1", "start": "16:00", "end": "18:00"},
        headers={"HX-Request": "true"},
    )
    assert added.status_code == 200
    assert "Вт, 16:00–18:00" in added.text

    partial = client.get(
        f"/tutor/schedules/{draft_id}/members/{member_id}/intervals"
    )
    assert partial.status_code == 200
    assert "Вт, 16:00–18:00" in partial.text


def test_intervals_partial_empty_state(owner, client, student_factory):
    response = _create_draft(client, name="Пустые интервалы")
    from app.database import SessionLocal
    from app.scheduling.models.schedule_draft import ScheduleDraft
    from app.scheduling.models.schedule_draft_member import ScheduleDraftMember

    student_id = student_factory(tutor_id=owner)
    with SessionLocal() as db:
        draft_id = db.query(ScheduleDraft).filter_by(name="Пустые интервалы").one().id
    client.post(
        f"/tutor/schedules/{draft_id}/members",
        data={"student_id": student_id},
        headers={"HX-Request": "true"},
    )
    with SessionLocal() as db:
        member_id = (
            db.query(ScheduleDraftMember).filter_by(draft_id=draft_id).one().id
        )

    partial = client.get(
        f"/tutor/schedules/{draft_id}/members/{member_id}/intervals"
    )
    assert "Интервалов пока нет — добавьте день и время." in partial.text


# --------------------------------------------------------------------------
# Модалка: закрытие, no-JS форма, партиал шапки
# --------------------------------------------------------------------------


def test_modal_close_is_wired_after_form_error(owner, client):
    """Модалка закрывается любым способом, в том числе после ошибки формы.

    Крестик, оверлей, Escape и «Отмена» выставляют `open = false`;
    повторная отрисовка формы приходит тем же фрагментом с тем же
    компонентом, поэтому закрытие работает и после ошибки.
    """
    response = _create_draft(client, name="   ")
    assert "Укажите название черновика." in response.text
    fragment = response.text
    assert "x-data=\"{ open: true }\"" in fragment
    assert 'x-show="open"' in fragment
    # Все четыре способа отмены меняют open, а не зовут отсутствующий close().
    assert fragment.count('open = false') >= 4


def test_modal_form_has_native_submit(owner, client):
    """У формы модалки есть method/action: без JS она отправляется POST."""
    response = client.get("/tutor/schedules/new", headers={"HX-Request": "true"})
    assert 'method="post"' in response.text
    assert 'action="/tutor/schedules"' in response.text


def test_draft_form_lets_server_validate(owner, client):
    """Проверки формы — серверные: браузер не блокирует отправку.

    С `required`/`type="number"` пустое название и мусор в составе
    останавливались бы до запроса, и вместо сообщения формы человек видел
    бы пузырёк «Please fill out this field». Поэтому у формы `novalidate`,
    а числовые поля — текстовые с `inputmode="numeric"`: значение «abc»
    доходит до сервера и получает своё сообщение.
    """
    for markup in (
        client.get("/tutor/schedules/new", headers={"HX-Request": "true"}).text,
        client.get("/tutor/schedules/new").text,
    ):
        assert "novalidate" in markup
        assert "required" not in markup
        assert 'type="number"' not in markup
        for field in ("min_members", "max_members", "lessons_per_week"):
            assert f'name="{field}"' in markup
            assert f'inputmode="numeric"' in markup


def test_garbage_members_reach_server_and_get_message(owner, client):
    """«abc» в составе — сообщение о целом числе, а не пузырёк браузера."""
    response = _create_draft(client, name="Мусор из формы", min_members="abc")
    assert "Минимальный состав — целое число." in response.text
    assert "Укажите минимальный состав группы." not in response.text


def test_new_draft_form_without_js_is_full_page(owner, client):
    """Открытие формы без JS — полноценная страница, а не пустой фрагмент."""
    response = client.get("/tutor/schedules/new")
    assert response.status_code == 200
    assert "Составление расписания" in response.text  # сайдбар страницы
    assert "Новый черновик" in response.text
    assert 'method="post"' in response.text
    assert 'action="/tutor/schedules"' in response.text
    # htmx-атрибутов нет: контейнера #modal на странице нет.
    assert "hx-post" not in response.text
    # Отмена без JS — ссылка на список.
    assert 'href="/tutor/schedules"' in response.text


def test_edit_form_without_js_is_full_page(owner, client):
    _create_draft(client, name="Правка без JS")
    draft_id = _draft_id_by_name("Правка без JS")

    page = client.get(f"/tutor/schedules/{draft_id}/edit")
    assert page.status_code == 200
    assert "Параметры черновика" in page.text
    assert 'method="post"' in page.text
    assert f'action="/tutor/schedules/{draft_id}"' in page.text
    assert "hx-post" not in page.text


def test_create_draft_error_without_js_is_full_page(owner, client):
    """Ошибка формы без JS — страница с сообщением, значения сохранены."""
    response = client.post(
        "/tutor/schedules",
        data={"name": "   ", "min_members": "2", "max_members": "4",
              "duration_min": "60", "lessons_per_week": "2"},
    )
    assert response.status_code == 200
    assert "Укажите название черновика." in response.text
    assert 'method="post"' in response.text
    assert "hx-post" not in response.text


def test_update_draft_error_without_js_is_full_page(owner, client):
    _create_draft(client, name="Ошибка без JS")
    draft_id = _draft_id_by_name("Ошибка без JS")

    response = client.post(
        f"/tutor/schedules/{draft_id}",
        data={"name": "   ", "min_members": "2", "max_members": "4",
              "duration_min": "60", "lessons_per_week": "2"},
    )
    assert response.status_code == 200
    assert "Укажите название черновика." in response.text
    assert f'action="/tutor/schedules/{draft_id}"' in response.text
    assert "hx-post" not in response.text


def test_draft_page_header_refreshes_on_save(owner, client):
    """Шапка черновика — партиал #draft-header по schedule-saved."""
    _create_draft(client, name="Шапочный")
    draft_id = _draft_id_by_name("Шапочный")

    page = client.get(f"/tutor/schedules/{draft_id}").text
    start = page.index('id="draft-header"')
    chunk = page[start : start + 400]
    assert f'hx-get="/tutor/schedules/{draft_id}/header"' in chunk
    assert 'hx-trigger="schedule-saved from:body"' in chunk

    # Партиал шапки отдаёт название и строку параметров.
    header = client.get(f"/tutor/schedules/{draft_id}/header")
    assert header.status_code == 200
    assert "Шапочный" in header.text
    assert "60 мин · 2 р/нед · мин. 2–макс. 4" in header.text
