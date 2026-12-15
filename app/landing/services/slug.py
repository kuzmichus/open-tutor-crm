"""Правила слага и названия лендинга — чистый сервис без диска и веба.

Слаг — это имя каталога лендинга в `LANDING_ROOT` и адрес публичной
страницы (`/lp/<slug>`), поэтому он проверяется до превращения в путь:
шаблон строгий и не пропускает `..`, `/`, `\\` и `\\x00`, а значит обход
каталога через слаг невозможен.

Регистр не нормализуется (`Foo` — ошибка, а не `foo`): на файловых
системах без учёта регистра (macOS, Windows) каталоги `Foo` и `foo` — один
и тот же, и приведение слага молча меняло бы адрес уже созданного
лендинга. Поэтому слаг обязан быть записан строчной латиницей сразу.

Список ошибок на русском, пустой список — значение корректно: так сервис
пригоден и для формы, и для повторной проверки в хранилище
(`create_landing`), не зная про FastAPI.
"""

import re

# Слаг: 3–50 знаков, только строчная латиница, цифры и дефис, без дефиса
# по краям.
SLUG_PATTERN = r"^[a-z0-9][a-z0-9-]{1,48}[a-z0-9]$"

# Имена, которые уже заняты раскладкой хранилища или префиксом публичных
# страниц: `main/` — главный лендинг, `assets/` — общий пул картинок,
# `lp/` — адрес курсовых страниц.
RESERVED_SLUGS = ("main", "assets", "lp")

SLUG_MIN_LENGTH = 3
SLUG_MAX_LENGTH = 50
TITLE_MAX_LENGTH = 100

_SLUG_RE = re.compile(SLUG_PATTERN)

ERROR_SLUG_FORMAT = (
    "Слаг — строчная латиница, цифры и дефис, от 3 до 50 символов, "
    "без дефиса в начале и в конце."
)
ERROR_SLUG_RESERVED = "Этот слаг зарезервирован — выберите другой."
ERROR_TITLE_EMPTY = "Название обязательно."
ERROR_TITLE_LONG = f"Название не длиннее {TITLE_MAX_LENGTH} символов."


def validate_slug(value: str) -> list[str]:
    """Ошибки слага; пустой список — слаг валиден.

    Резерв проверяется до формата: `lp` короче минимума, но сообщение о
    зарезервированном имени точнее объясняет отказ.
    """
    if isinstance(value, str) and value in RESERVED_SLUGS:
        return [ERROR_SLUG_RESERVED]
    if not isinstance(value, str) or not _SLUG_RE.fullmatch(value):
        return [ERROR_SLUG_FORMAT]
    return []


def validate_title(value: str) -> list[str]:
    """Ошибки названия: обязательно после `strip`, не длиннее 100 знаков."""
    title = value.strip() if isinstance(value, str) else ""
    if not title:
        return [ERROR_TITLE_EMPTY]
    if len(title) > TITLE_MAX_LENGTH:
        return [ERROR_TITLE_LONG]
    return []