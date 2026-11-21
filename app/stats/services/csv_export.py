"""CSV-выгрузка вкладки «Ученики»: те же строки, что в таблице, без пагинации.

UTF-8 с BOM и разделитель «;» — файл открывается в Excel с кириллицей двойным
кликом, без мастера импорта (design D9). Числа пишутся без форматирования
(неразрывные пробелы в деньгах сломали бы разбор), даты — в зоне педагога.
"""

import csv
from io import StringIO

from app.common.services.csv_safe import safe_csv_cell
from app.stats.services.presentation import hours_label, week_rate_label
from app.stats.services.student_rows import ACTIVITY_LABELS
from app.student.services.presentation import (
    next_lesson_label,
    short_date_label,
    status_label,
    student_full_name,
)

# Заголовок выгрузки. Названия колонок совпадают с таблицей вкладки.
CSV_HEADERS = (
    "Имя",
    "Педагог",
    "Статус",
    "Активность",
    "Цена занятия",
    "Баланс",
    "Занятий/нед",
    "Часов/нед",
    "Последнее",
    "Следующее",
    "Email",
    "Телефон",
    "Создан",
)


def students_csv_text(rows: list[dict], tutor) -> str:
    """CSV-текст списка учеников; BOM добавляется вызывающей стороной записи.

    Текстовые колонки (имя, email, телефон) нейтрализуются: имя попадает
    сюда из анонимной заявки публичной записи, и ячейка с «=» исполнялась
    бы таблицей как формула (аудит run-1, low). Числовые колонки не
    нейтрализуются — отрицательный баланс легален.
    """
    buffer = StringIO(newline="")
    writer = csv.writer(buffer, delimiter=";")
    writer.writerow(CSV_HEADERS)
    for row in rows:
        student = row["student"]
        writer.writerow(
            [
                safe_csv_cell(student_full_name(student)),
                tutor.name,
                status_label(student.status),
                ACTIVITY_LABELS.get(row["activity"], ""),
                row["last_price"] if row["last_price"] is not None else "",
                row["balance"],
                week_rate_label(row["week_count"]),
                hours_label(row["hours_week"]),
                short_date_label(row["last_lesson_at"], tutor),
                next_lesson_label(row["next_at"], tutor),
                safe_csv_cell(student.email or ""),
                safe_csv_cell(student.phone or ""),
                short_date_label(student.created_at, tutor),
            ]
        )
    return buffer.getvalue()
