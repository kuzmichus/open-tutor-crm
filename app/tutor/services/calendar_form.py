"""Разбор формы «Календарь»: часовой пояс, учебный год, рабочее время, уроки.

Кварталы хранятся строками «ММ-ДД» без года (design D6): пресеты серии
уроков подставляют ближайшую будущую дату в момент использования. Дата
четверти необязательна: пустое поле очищает значение (NULL) — пресет
такой четверти не показывается, серия создаётся без даты окончания.
Длительность урока валидируется по закрытому списку LESSON_DURATIONS —
источник истины живёт в модуле lesson (design D7). Рабочее время —
целые часы «ЧЧ:ММ» (design D2), границы сетки календаря. Желаемая
нагрузка в неделю — целые астрономические часы 1..168 (design D4),
пустое поле = параметр не задан. Коэффициент подготовки — доля
длительности урока на подготовку и проверку ДЗ, 0..5; пустое поле
возвращает значение по умолчанию 0.7.
"""

import re
from decimal import Decimal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.common.services.forms import decimal_or_none, int_or_none
from app.lesson.models.lesson import LESSON_DURATIONS
from app.tutor.models.tutor_settings import (
    DEFAULT_PREPARATION_COEFFICIENT,
    PREPARATION_COEFFICIENT_MAX,
    WEEKLY_LOAD_MAX_HOURS,
)

# «ММ-ДД»: месяц 01–12, день — по календарю месяца.
_QUARTER_RE = re.compile(r"^(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$")

# «ЧЧ:ММ»: часы 00–23, минуты 00–59. Минуты отбраковываются отдельно
# (рабочее время выбирается целыми часами), поэтому паттерн только
# проверяет форму строки.
_TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


def _parse_whole_hour(raw: str) -> str | None:
    """«ЧЧ:ММ» с минутами 00 → та же строка; иначе None."""
    if not _TIME_RE.match(raw) or raw[3:] != "00":
        return None
    return raw

QUARTER_FIELDS = ("quarter1_end", "quarter2_end", "quarter3_end", "quarter4_end")

QUARTER_LABELS = {
    "quarter1_end": "I четверть",
    "quarter2_end": "II четверть",
    "quarter3_end": "III четверть",
    "quarter4_end": "IV четверть",
}


def _is_valid_timezone(name: str) -> bool:
    """True, если имя распознаётся IANA TZDB (без fallback на UTC)."""
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        return False
    return True


def parse_calendar_form(form: dict) -> tuple[dict | None, list[str]]:
    """Разбирает форму календаря: (значения для записи, ошибки)."""
    errors: list[str] = []

    timezone = (form.get("timezone") or "").strip()
    if timezone and not _is_valid_timezone(timezone):
        errors.append("Часовой пояс — выберите зону из списка.")
    if not timezone:
        errors.append("Укажите часовой пояс.")

    values: dict = {}

    for field in QUARTER_FIELDS:
        raw = (form.get(field) or "").strip()
        if raw == "":
            # Пустая дата — не ошибка: репетитор может не вести учебный год
            # по четвертям. Тогда пресетов «До конца N четв.» нет, а серия
            # создаётся без даты окончания (штатная валидация урока решает,
            # допустимо ли это). None очищает прежнее значение в настройках.
            values[field] = None
        elif not _QUARTER_RE.match(raw):
            errors.append(f"{QUARTER_LABELS[field]} — дата в формате ММ-ДД.")
        else:
            values[field] = raw

    duration = int_or_none((form.get("default_lesson_duration") or "").strip())
    if duration not in LESSON_DURATIONS:
        errors.append("Длительность урока по умолчанию — из списка длительностей.")
    else:
        values["default_lesson_duration"] = duration

    price_raw = (form.get("default_lesson_price") or "").strip()
    if price_raw == "":
        values["default_lesson_price"] = None
    else:
        price = int_or_none(price_raw)
        if price is None or price < 0:
            errors.append("Стоимость урока по умолчанию — целое число не меньше нуля.")
        else:
            values["default_lesson_price"] = price

    # «Желаемая нагрузка в неделю» — рабочие астрономические часы (60 минут)
    # для комфортной занятости. Пустое поле допустимо и очищает параметр
    # (NULL); иначе — целое число от 1 до числа часов в неделе.
    load_raw = (form.get("weekly_load_hours") or "").strip()
    if load_raw == "":
        values["weekly_load_hours"] = None
    else:
        load = int_or_none(load_raw)
        if load is None or not 1 <= load <= WEEKLY_LOAD_MAX_HOURS:
            errors.append(
                "Желаемая нагрузка — целое число часов в неделю "
                f"от 1 до {WEEKLY_LOAD_MAX_HOURS}."
            )
        else:
            values["weekly_load_hours"] = load

    # «Коэффициент подготовки» — доля длительности урока, уходящая на
    # подготовку и проверку ДЗ. Пустое поле возвращает значение по
    # умолчанию (0.7), а не ошибку: параметр всегда имеет осмысленное
    # значение. Ноль допустим (репетитор не готовится отдельно), верхняя
    # граница отсекает опечатки.
    coefficient_raw = (form.get("preparation_coefficient") or "").strip()
    if coefficient_raw == "":
        values["preparation_coefficient"] = DEFAULT_PREPARATION_COEFFICIENT
    else:
        coefficient = decimal_or_none(coefficient_raw)
        if (
            coefficient is None
            or not Decimal(0) <= coefficient <= PREPARATION_COEFFICIENT_MAX
        ):
            errors.append(
                "Коэффициент подготовки — число от 0 до "
                f"{PREPARATION_COEFFICIENT_MAX} (например, 0.7)."
            )
        else:
            values["preparation_coefficient"] = coefficient

    # Рабочее время — границы сетки календаря. Целые часы только (дизайн
    # D2): строка сетки моделируется часом, нецелые интервалы ломали бы
    # выравнивание конечной метки и маппинг курсора при драге.
    workday_start = _parse_whole_hour((form.get("workday_start") or "").strip())
    workday_end = _parse_whole_hour((form.get("workday_end") or "").strip())
    if workday_start is None or workday_end is None:
        errors.append("Рабочее время — целые часы в формате ЧЧ:ММ.")
    elif workday_start >= workday_end:
        errors.append("Рабочее время — начало должно быть раньше окончания.")
    else:
        values["workday_start"] = workday_start
        values["workday_end"] = workday_end

    if errors:
        return None, errors

    values["timezone"] = timezone
    return values, []
