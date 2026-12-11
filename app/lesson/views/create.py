"""Создание урока: форма (GET), сохранение (POST) и переход из окна.

GET `/tutor/lessons/new` — два ответа по виду запроса (правило AGENTS.md
«без `HX-Request` POST отвечает 303»): фрагмент `lesson/_form.html` в
контейнер `#modal` для htmx (кнопка «Создать урок» на странице списка,
календарь, окно записи) и полноценная страница `form_page.html` с теми
же полями для обычной навигации — по ней приходит переход «Создать
занятия» из черновика расписания (TOCRM-83).

Предзаполнение:

- `?starts_at=` (из календаря) — «Начало»; значение трактуется как
  настенное время в зоне педагога; некорректное просто игнорируется;
- `?duration_min=` (из окна для записи) — «Длительность» из закрытого
  списка, вне списка игнорируется;
- `?group_id&draft_id&weekday&start_min` (из POST «Создать занятия»,
  TOCRM-83) — цель-группа, тип «Групповой», серия с одним слотом,
  интервал и дата окончания из `schedule_prefill.window_prefill`.
  Чужие/несуществующие id и мусорный query игнорируются: предзаполнение
  — удобство, а не источник истины.

POST принимает форму: одиночный урок либо, при включённом «Повторять
урок», серия. Успех — пустое тело закрывает модалку свопом (htmx) или
303 на список (обычная отправка), событие `lesson-saved` обновляет
таблицу списка.

Очистка черновика (TOCRM-83): если в форме пришёл свой `draft_id` и
успешно сохранена **полная** групповая серия (интервал — неделя, разных
недельных слотов не меньше `draft.lessons_per_week`), участники удаляются
из черновика той же транзакцией, что и серия. Одиночный урок, неполное
расписание и ошибки — состав не трогается. Невалидный/чужой `draft_id`
не ломает сохранение: контекст игнорируется.

Цель урока проверяется на принадлежность репетитору (`validate_targets`):
иначе можно было бы «подложить» урок чужому ученику или группе.

Перед записью проверяется недоступность (design.md D5, D6): если день
(или дни серии) попадает в отметку, форма возвращается с баннером и
присланными значениями, а уроки не создаются — пока пользователь не
подтвердит отправку (`ack_unavailable=1`).
"""

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.common.access import require_tutor_id
from app.common.responses import is_htmx, saved_response
from app.common.services.tutor_time import to_local
from app.database import get_db
from app.gcalendar.services.sync import sync_lessons
from app.group.models.group_member import GroupMember
from app.lesson.services.lesson_form import (
    lesson_form_context,
    parse_duration_min,
    parse_lesson_form,
    parse_starts_at,
    validate_targets,
)
from app.lesson.services.lesson_writer import create_series, create_single_lesson
from app.lesson.services.schedule_prefill import window_prefill
from app.lesson.services.unavailability_check import (
    lesson_unavailability_warning,
    warning_context,
)
from app.scheduling.models.schedule_draft import ScheduleDraft
from app.scheduling.services.access import get_owned_schedule_draft
from app.scheduling.services.drafts import member_student_ids
from app.scheduling.services.members import clear_members
from app.templating import templates
from app.tutor.models.tutor import Tutor

router = APIRouter()

LESSONS_URL = "/tutor/lessons"


def _render_form(
    request: Request,
    db: Session,
    tutor: Tutor,
    *,
    full_page: bool = False,
    **context_kwargs,
) -> HTMLResponse:
    """Форма урока в нужном виде: модальный фрагмент или полная страница.

    Один контекст на оба вида: полная страница оборачивает общий фрагмент
    полей в `base.html` и не дублирует бизнес-поля. Полная страница
    отдаётся только там, где форма открыта переходом из черновика
    (`full_page`): остальные точки входа (список уроков, календарь, окно
    записи) ждут в `#modal` фрагмент и при обычном GET без `HX-Request`.
    """
    context = lesson_form_context(db, tutor=tutor, **context_kwargs)
    if full_page and not is_htmx(request):
        return templates.TemplateResponse(request, "lesson/form_page.html", context)
    return templates.TemplateResponse(request, "lesson/_form.html", context)


@router.get(f"{LESSONS_URL}/new", response_class=HTMLResponse)
def new_lesson_form(
    request: Request,
    starts_at: str | None = None,
    duration_min: str | None = None,
    ack_unavailable: str | None = None,
    group_id: str | None = None,
    draft_id: str | None = None,
    weekday: str | None = None,
    start_min: str | None = None,
    slot: list[str] | None = Query(default=None),
    member_ids: list[str] | None = Query(default=None),
    db: Session = Depends(get_db),
    tutor_id: str = Depends(require_tutor_id),
) -> HTMLResponse:
    """Форма создания: модальный фрагмент (htmx) или полная страница.

    Про параметры `starts_at`/`duration_min`/`ack_unavailable` — см.
    docstring модуля; про `group_id`/`draft_id`/`weekday`/`start_min` и
    повторяющиеся `slot`/`member_ids` — в `schedule_prefill`.
    `?ack_unavailable=1` приходит из календаря после клиентского
    подтверждения и переносится скрытым полем: повторно сервер не
    спрашивает (design.md D5, п. 4), но проверку всё равно выполняет.
    """
    tutor = db.get(Tutor, tutor_id)
    prefill = parse_starts_at(starts_at, tutor)
    duration = parse_duration_min(duration_min)
    data = {
        key: value
        for key, value in (("starts_at", prefill), ("duration_min", duration))
        if value is not None
    }
    # Переход из черновика (TOCRM-83): поверх календарного префилла —
    # окно планирования; не разрешившиеся значения игнорируются сервисом.
    draft_prefill = window_prefill(
        db,
        tutor,
        group_id=group_id,
        draft_id=draft_id,
        weekday=weekday,
        start_min=start_min,
        slots=slot,
        member_ids=member_ids,
    )
    data.update(draft_prefill or {})
    return _render_form(
        request,
        db,
        tutor,
        # Страница — только у перехода из окна: везде остальное GET
        # открывает модалку, как и раньше (её используют список, календарь
        # и окно записи обычным, не htmx, запросом в части тестов).
        full_page=draft_prefill is not None,
        data=data or None,
        ack_unavailable=ack_unavailable in {"1", "on", "true", "yes"},
    )


def _draft_for_cleanup(
    db: Session, draft_id: str | None, tutor_id: str
) -> ScheduleDraft | None:
    """Свой черновик для очистки после сохранения; иначе None (TOCRM-83).

    `draft_id` — необязательный контекст: чужой и несуществующий
    игнорируются (не 404), сохранение урока не зависит от него.
    """
    if not draft_id:
        return None
    try:
        return get_owned_schedule_draft(db, draft_id, tutor_id)
    except HTTPException:
        # Чужой/несуществующий черновик — просто нет контекста очистки.
        # Ошибки БД не глушим: сохранение урока не должно их маскировать.
        return None


def _series_is_complete(
    data: dict, draft: ScheduleDraft, lessons: list, tutor
) -> bool:
    """Полная групповая серия: неделя и каждое начало дало занятие.

    Считаются **разные фактические начала** занятий — пара
    `(weekday, start_time)`. `end_time` в слоте нужен только панели
    расписания: `series_generator` его игнорирует и создаёт уроки по
    началу, поэтому два слота «Пн 18:00–19:00» и «Пн 18:00–20:00» дают
    дубли уроков на одно время, а не два занятия в неделю.

    Объявленного слота недостаточно: короткий `until_date` может дать
    уроки не по всем дням (слот после даты окончания вообще не даёт
    занятий). Поэтому полнота требует, чтобы **каждое** необходимое
    начало действительно присутствовало среди созданных уроков — иначе
    учеников нельзя переводить из черновика: для них занятия не созданы.

    `interval_weeks=1` обязателен: серия с интервалом в две недели не
    даёт `lessons_per_week` занятий в неделю. Цель — группа: при
    переключении на индивидуальный урок состав недельного черновика не
    очищается. Накопление между разными сохранениями не реализуется
    (согласовано в плане реализации).
    """
    if data.get("type") != "group" or not data.get("group_id"):
        return False
    if not data.get("repeat") or (data.get("interval_weeks") or 1) != 1:
        return False
    slots = data.get("slots") or []
    required = {(slot["weekday"], slot["start_time"]) for slot in slots}
    if len(required) < draft.lessons_per_week:
        return False
    created = set()
    for lesson in lessons:
        local = to_local(lesson.starts_at, tutor)
        created.add((local.weekday(), local.strftime("%H:%M")))
    return required <= created


def _cleanup_target_ids(
    db: Session, data: dict, draft: ScheduleDraft
) -> set[str]:
    """Кого удалить из черновика после полной серии (TOCRM-83/84).

    Без `member_ids` — весь состав черновика (прежнее поведение). С
    `member_ids` — только присланная подгруппа: авторазбиение переводит в
    группу часть состава, остальные ученики и их интервалы остаются.
    Пустой присланный список — безопасный no-op, а не «удалить всё».

    На полноценной странице пользователь может сменить созданную группу
    на другую свою: тогда занятия созданы не для учеников черновика, и
    удалять их нельзя. Очистка допускается, только когда цель содержит
    всех переводимых учеников (совпадение по включению: у группы могут
    быть и другие участники).
    """
    group_id = data.get("group_id")
    if not group_id:
        return set()

    current = set(member_student_ids(db, draft.id))
    raw_members = data.get("member_ids")
    if raw_members is None:
        expected = current
    else:
        expected = {student_id for student_id in raw_members if student_id}
    if not expected or not expected <= current:
        return set()

    actual = set(
        db.scalars(
            select(GroupMember.student_id).where(
                GroupMember.group_id == group_id
            )
        ).all()
    )
    return expected if expected <= actual else set()


@router.post(LESSONS_URL, response_class=HTMLResponse)
async def create_lesson_view(
    request: Request,
    db: Session = Depends(get_db),
    tutor_id: str = Depends(require_tutor_id),
):
    """Создаёт урок или серию; `tutor_id` берётся только из сессии.

    Зона педагога берётся из его карточки и передаётся в разбор формы:
    введённое время — настенное время педагога (design D6).
    """
    tutor = db.get(Tutor, tutor_id)
    form = await request.form()
    data, errors = parse_lesson_form(form, tutor)
    # Контекст подгруппы (TOCRM-84): `None` — поле не пришло (старый режим
    # очистки всего состава), список — явный выбор. Пустой присланный
    # список остаётся списком и не превращается в «удалить всё».
    data["member_ids"] = (
        [value for value in form.getlist("member_ids") if value]
        if "member_ids" in form
        else None
    )
    errors += validate_targets(db, tutor_id, data)
    # Создание всегда даёт «Запланирован» (спека lesson-management): поля
    # «Проведение» в форме создания нет, и присланный статус — мусор от
    # устаревшей страницы. Сервис записи статус принимает (им пользуются
    # тесты и будущие импорты), поэтому гасим его здесь, а не в writer'е.
    data["status"] = None

    # Черновик для очистки проверяется до записи: невалидный контекст не
    # ломает сохранение (TOCRM-83), а валидный нужен в той же транзакции.
    draft = _draft_for_cleanup(db, form.get("draft_id"), tutor_id)

    # Предупреждение считается до записи: уроки не должны создаваться,
    # пока пользователь не подтвердил постановку в отмеченный день (D5).
    warning = None
    if not errors and not data.get("ack_unavailable"):
        warning = lesson_unavailability_warning(db, tutor_id, data, tutor)

    lessons: list = []
    if not errors and warning is None:
        if data["repeat"]:
            # Атомарность очистки (TOCRM-83): серия коммитится вместе с
            # удалением участников одной транзакцией; при ошибке откат
            # затирает обе операции, ранее созданная группа остаётся.
            lessons, errors = create_series(db, data, tutor, commit=draft is None)
            if not errors and draft is not None and _series_is_complete(
                data, draft, lessons, tutor
            ):
                # Состав удаляется только если выбранная группа действительно
                # содержит переводимых учеников: цель могли сменить на другую
                # свою группу — тогда серия сохраняется без очистки. При
                # авторазбиении удаляется только присланная подгруппа.
                target_ids = _cleanup_target_ids(db, data, draft)
                if target_ids:
                    clear_members(db, draft, target_ids)
                db.commit()
            elif not errors:
                # Серия валидна, но полнота не достигнута: подтверждаем
                # серию без очистки — отдельной транзакцией, как прежде.
                db.commit()
        else:
            lesson, errors = create_single_lesson(db, data, tutor)
            lessons = [lesson] if lesson is not None else []
        if not errors:
            # Уроки уже сохранены: синхронизация с Google best-effort
            # и не ломает создание (design D2, D10).
            sync_lessons(db, tutor, lessons)

    if errors or warning is not None:
        return _render_form(
            request,
            db,
            tutor,
            # Ошибка/предупреждение перерисовывают ту же страницу, с которой
            # пришла форма из черновика: draft_id и member_ids сохранены,
            # значения полей и предзаполнение не теряются (TOCRM-83/84).
            full_page=draft is not None,
            data=data,
            errors=errors,
            unavailable_warning=warning_context(warning),
        )

    # После сохранения серии из черновика возвращаемся в него с явным
    # запуском разбиения: следующая итерация считает уже оставшийся
    # состав (TOCRM-84). `done=1` — только когда очистка опустошила
    # состав. Одиночный урок переход не меняет.
    if draft is not None and data.get("repeat"):
        suffix = "&done=1" if not member_student_ids(db, draft.id) else ""
        return RedirectResponse(
            f"/tutor/schedules/{draft.id}?run=1{suffix}", status_code=303
        )

    return saved_response(request, "lesson-saved", LESSONS_URL)
