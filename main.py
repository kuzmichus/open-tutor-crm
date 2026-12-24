"""Точка входа приложения.

Запуск:  uv run uvicorn main:app --host 0.0.0.0 --port 8000

Схему базы создаёт только Alembic — перед первым запуском выполните
`uv run alembic upgrade head` (в Docker миграции идут одноразовым
контейнером `migrate` до старта приложения).
"""

from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app import __version__ as APP_VERSION
from app.booking.views import router as booking_router
from app.cabinet.views import router as cabinet_router
from app.calendar.views import router as calendar_router
from app.common.static_files import RevalidatingStaticFiles
from app.common.views import router as common_router
from app.common.views.not_found import not_found
from app.finance.views import router as finance_router
from app.files.views import router as files_router
from app.group.views import router as group_router
from app.homework.views import router as homework_router
from app.landing.views import router as landing_router
from app.lead.views import router as lead_router
from app.lesson.views import router as lesson_router
from app.mailing.views import router as mailing_router
from app.scheduling.views import router as scheduling_router
from app.slot.views import router as slot_router
from app.stats.views import router as stats_router
from app.student.views import router as student_router
from app.task.views import router as task_router
from app.tutor.views import router as tutor_router
from app.unavailability.views import router as unavailability_router

_STATIC_DIR = Path(__file__).resolve().parent / "app" / "static"


def create_app() -> FastAPI:
    app = FastAPI(title="Open Tutor CRM", version=APP_VERSION)
    app.include_router(common_router)
    app.include_router(tutor_router)
    app.include_router(calendar_router)
    app.include_router(student_router)
    app.include_router(group_router)
    app.include_router(lesson_router)
    app.include_router(mailing_router)
    app.include_router(homework_router)
    app.include_router(finance_router)
    app.include_router(unavailability_router)
    app.include_router(slot_router)
    # Составление расписания: черновики подбора окон (`/tutor/schedules`).
    app.include_router(scheduling_router)
    app.include_router(booking_router)
    # Заявки: страница кабинета `/tutor/leads` и публичные формы `/f/...`.
    app.include_router(lead_router)
    app.include_router(stats_router)
    app.include_router(task_router)
    # Лендинг: публичные картинки редактора (`/landing-assets/...`).
    # Саму страницу с `/` отдаёт общий роутер (см. app/common/views/index.py).
    app.include_router(landing_router)
    # Файлы: `GET /files/{file_id}` — общий адрес скачивания для репетитора,
    # ученика и родителя (доступ проверяется по их сессиям).
    app.include_router(files_router)
    # Кабинет ученика: публичные страницы (`/invite/<token>`,
    # `/student/login`) и страницы с сессией ученика (`/student`).
    app.include_router(cabinet_router)
    # Кастомная страница 404 вместо стандартного JSON/Not Found.
    app.add_exception_handler(404, not_found)
    # Статические ассеты (htmx и т.п.) отдаются локально, без CDN;
    # всегда с ревалидацией — иначе открытая вкладка работала бы со
    # старым JS после обновления файла (см. app/common/static_files.py).
    app.mount("/static", RevalidatingStaticFiles(directory=_STATIC_DIR), name="static")
    return app


app = create_app()
