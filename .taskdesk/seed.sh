#!/usr/bin/env bash
# Наполнение тестового стенда Open Tutor CRM данными (контракт stands/seed).
#
# TaskDesk запускает скрипт до stand-up.sh и передаёт выбранный пресет
# в переменной TD_SEED_PRESET (пустая строка — «— без пресета —», это demo).
# База ещё пустая: схему поднимаем миграциями Alembic сами, как это делает
# stand-up.sh. Последняя непустая строка stdout — JSON с учётными данными,
# TaskDesk показывает её в заметке на карточке running.
set -euo pipefail

cd "$(dirname "$0")/.."

# База по умолчанию — SQLite в корне чекаута, как в [stand.env] stand.toml.
export DATABASE_URL="${DATABASE_URL:-sqlite:///./tutor.db}"

# Ровно версии из uv.lock, без dev-зависимостей; повторный запуск из кэша uv.
uv sync --frozen --no-dev

# Схема: доводим базу до head (идемпотентно, в том числе для чистой базы).
uv run --no-sync alembic upgrade head

# Пресет minimal — только карточка репетитора; всё остальное (включая пустой
# выбор «— без пресета —») — полный демо-учебный год существующим скриптом.
case "${TD_SEED_PRESET:-}" in
  minimal)
    uv run --no-sync python scripts/seed_minimal.py
    ;;
  *)
    uv run --no-sync python scripts/seed_demo.py
    ;;
esac

# Второй репетитор нужен для кейса изоляции CTA (TOCRM-C-410).
uv run --no-sync python - <<'PY'
from sqlalchemy import select

from app.database import SessionLocal
from app.tutor.models.tutor import Tutor
from app.tutor.models.tutor_settings import TutorSettings
from app.tutor.services.password_hasher import PasswordHasher
from scripts.seed_demo import TUTOR_TIMEZONE

with SessionLocal() as db:
    existing = db.scalar(select(Tutor).where(Tutor.email == "second@example.com"))
    if existing is None:
        tutor = Tutor(
            name="Второй Репетитор",
            email="second@example.com",
            password_hash=PasswordHasher().hash("12345678"),
            phone="+7 927 000-00-02",
            about="Репетитор по физике.",
            subject="Физика",
            experience="8 лет.",
            timezone=TUTOR_TIMEZONE,
        )
        db.add(tutor)
        db.flush()
        db.add(
            TutorSettings(
                tutor_id=tutor.id,
                reminder_offsets=[60, 1440],
                digest_time="08:30",
                workday_start="07:00",
                workday_end="22:00",
                default_lesson_duration=60,
                default_lesson_price=1500,
                quarter1_end="10-25",
                quarter2_end="12-25",
                quarter3_end="03-20",
                quarter4_end="05-25",
            )
        )
        db.commit()
PY

# Контракт кред (stands/seed): последняя непустая строка stdout — JSON.
# Значения дублируют константы TUTOR_EMAIL/TUTOR_PASSWORD из
# scripts/seed_demo.py — осознанно: парсить их в bash из питон-скрипта
# хрупче одной строки printf.
printf '{"login": "demo@example.com", "password": "12345678"}\n'
