"""Закрытый реестр шаблонов курсовых лендингов.

Один источник истины для селекта формы создания, проверки id шаблона и
рендера черновика. Записи указывают на файлы в корне шаблонов модуля
(`app/landing/templates/`): `default` — внутренний шаблон главного
лендинга (в селекте скрыт), `course` и `marathon` — доступны при создании.
В TOCRM-76 заглушки `course.html.j2` и `marathon.html.j2` заменяются
готовой вёрсткой без правки реестра и маршрутов.
"""

from dataclasses import dataclass

# id шаблона, выбранный в форме создания по умолчанию.
DEFAULT_CREATE_TEMPLATE_ID = "course"

# Ошибка для id шаблона вне списка доступных при создании.
ERROR_TEMPLATE_UNKNOWN = "Неизвестный шаблон лендинга."


@dataclass(frozen=True)
class LandingTemplate:
    """Запись реестра: id, подпись в селекте и файл шаблона."""

    id: str
    label: str
    filename: str
    selectable: bool = True


# Порядок кортежа задаёт порядок пунктов в селекте формы.
LANDING_TEMPLATES = (
    LandingTemplate(
        id="default",
        label="Страница по умолчанию",
        filename="default_page.html.j2",
        selectable=False,
    ),
    LandingTemplate(
        id="course",
        label="Онлайн-курс",
        filename="course.html.j2",
    ),
    LandingTemplate(
        id="marathon",
        label="Марафон",
        filename="marathon.html.j2",
    ),
)

_BY_ID = {entry.id: entry for entry in LANDING_TEMPLATES}


def template_choices() -> tuple[LandingTemplate, ...]:
    """Шаблоны, доступные в селекте формы создания."""
    return tuple(entry for entry in LANDING_TEMPLATES if entry.selectable)


def get_template(template_id: str) -> LandingTemplate | None:
    """Запись реестра по id; `None` — id вне реестра."""
    return _BY_ID.get(template_id)


def is_available_template(template_id: str) -> bool:
    """True, если шаблон можно выбрать при создании курсового лендинга.

    Внутренний `default` в реестре есть, но для создания недоступен:
    это шаблон главного лендинга, а не курсовой.
    """
    entry = get_template(template_id)
    return entry is not None and entry.selectable


def render_template_draft(
    template_id: str, *, title: str, tutor_id: str
) -> str:
    """Рендерит черновик курсового лендинга выбранным шаблоном.

    В заглушки передаются только название и id репетитора; экранирование
    делает сам `.j2`-шаблон (`| e`), потому что расширение `.j2` не входит
    в `select_autoescape` общего Jinja-окружения.
    """
    if not is_available_template(template_id):
        raise ValueError(ERROR_TEMPLATE_UNKNOWN)
    entry = get_template(template_id)
    assert entry is not None
    from app.templating import templates

    template = templates.env.get_template(entry.filename)
    return template.render(title=title, tutor_id=tutor_id)
