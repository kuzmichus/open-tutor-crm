"""Юнит-тесты правил слага и названия лендинга.

Диск и веб здесь не участвуют: проверяется только чистый сервис
`app/landing/services/slug.py`.
"""

import pytest

from app.landing.services.slug import (
    ERROR_SLUG_FORMAT,
    ERROR_SLUG_RESERVED,
    ERROR_TITLE_EMPTY,
    ERROR_TITLE_LONG,
    RESERVED_SLUGS,
    validate_slug,
    validate_title,
)

# --------------------------------------------------------------------------
# Слаг
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "slug",
    ["abc", "python-course", "a1b", "x" * 49 + "0", "0" + "x" * 49],
    ids=[
        "shortest-valid",
        "words",
        "digit-mix",
        "length-50-starts-letter",
        "length-50-starts-digit",
    ],
)
def test_valid_slug_has_no_errors(slug):
    """Валидный слаг не даёт ошибок."""
    assert validate_slug(slug) == []


@pytest.mark.parametrize(
    "slug",
    [
        "",
        "ab",
        "x" * 51,
        "Python",
        "курс",
        "-course",
        "course-",
        "a_b",
        "..",
        "a/b",
        "a\\b",
        " python ",
    ],
    ids=[
        "empty",
        "too-short",
        "too-long",
        "uppercase",
        "cyrillic",
        "leading-dash",
        "trailing-dash",
        "underscore",
        "dots",
        "slash",
        "backslash",
        "spaces",
    ],
)
def test_invalid_slug_gets_error(slug):
    """Нарушение формата — ошибка на русском."""
    errors = validate_slug(slug)

    assert errors == [ERROR_SLUG_FORMAT]
    assert all("слаг" in error.lower() for error in errors)


@pytest.mark.parametrize("slug", RESERVED_SLUGS)
def test_reserved_slug_is_rejected(slug):
    """Зарезервированные имена раскладки не принимаются."""
    assert validate_slug(slug) == [ERROR_SLUG_RESERVED]


# --------------------------------------------------------------------------
# Название
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "title",
    ["Курс Python", "  Курс Python  ", "x" * 100],
    ids=["plain", "trimmed", "length-100"],
)
def test_valid_title_has_no_errors(title):
    """Название проходит, если после обрезки оно непустое и не длиннее 100."""
    assert validate_title(title) == []


@pytest.mark.parametrize(
    "title", ["", "   ", "\t\n"], ids=["empty", "spaces", "whitespace"]
)
def test_empty_title_is_rejected(title):
    """Пустое и пробельное название — ошибка «название обязательно»."""
    assert validate_title(title) == [ERROR_TITLE_EMPTY]


def test_too_long_title_is_rejected():
    """Название из 101 знака не проходит."""
    assert validate_title("x" * 101) == [ERROR_TITLE_LONG]