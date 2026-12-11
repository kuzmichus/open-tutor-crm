"""Страница черновика расписания: два независимых списка с формами.

Ученики — по времени добавления, интервалы — по дню недели и времени
начала. Оба списка обновляются мгновенными htmx-действиями без кнопки
«Сохранить»: успех возвращает готовый партиал, ошибка — форму строки с
сообщением. Чужой черновик отвечает как отсутствующий (404).

`?run=1` — явный запуск подбора окон: страница включает тот же партиал
«Предложенные окна», что и `/windows`, поэтому без JS результат виден на
полной странице. Без параметра секция показывает начальную подсказку.
"""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.scheduling.services.access import get_owned_schedule_draft, require_tutor_id
from app.scheduling.services.page_context import page_context
from app.scheduling.services.panel_context import draft_page_context
from app.scheduling.services.plan_view import windows_context
from app.scheduling.services.presentation import STALE_DELETE_MESSAGE
from app.templating import templates

router = APIRouter()


@router.get("/tutor/schedules/{draft_id}", response_class=HTMLResponse)
def draft_page(
    request: Request,
    draft_id: str,
    run: str = "",
    create_error: str = "",
    split_error: str = "",
    done: str = "",
    stale_delete: str = "",
    db: Session = Depends(get_db),
    tutor_id: str = Depends(require_tutor_id),
) -> HTMLResponse:
    """Карточка черновика; чужая отвечает как отсутствующая (404).

    `?create_error=` приходит с POST «Создать занятия» (TOCRM-83), когда
    штатная валидация группы не пропустила автоимя: ошибку показываем на
    карточке, а не теряем при молчаливом редиректе. `?split_error=` —
    фиксированное сообщение о расхождении слотов (TOCRM-84); `?done=1` —
    состав опустел после последней серии. `?stale_delete=1` — быстрая
    кнопка удаления пустого черновика сработала при уже пополненном составе
    (TOCRM-85): удаление отменено, флаг живёт в адресе как `done`.
    """
    draft = get_owned_schedule_draft(db, draft_id, tutor_id)
    # Оба контекста несут ключ `draft`, поэтому объединяем словари, а не
    # передаём их аргументами: дубль ключа — это ошибка вызова.
    context = {
        **draft_page_context(db, tutor_id, draft),
        **windows_context(
            db,
            draft,
            run=run == "1",
            split_error=split_error,
            done=done == "1",
        ),
    }
    if create_error:
        context["create_error"] = create_error
    # Текст фиксированный: query-параметр — только флаг, произвольную строку
    # из адреса в разметку не подставляем.
    if stale_delete == "1":
        context["stale_delete_message"] = STALE_DELETE_MESSAGE
    return templates.TemplateResponse(
        request,
        "scheduling/draft.html",
        page_context(db, tutor_id, **context),
    )
