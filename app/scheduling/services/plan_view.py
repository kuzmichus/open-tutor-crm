"""Контекст секции «Предложенные окна» на странице черновика.

Собирает состояние партиала `_windows.html` для обоих путей: партиала
`/windows` и полной страницы с `?run=1`. Движок вызывается только по
явному запуску (`run=True`); без него секция показывает начальную
подсказку, не читая интервалы и не считая окна.

Движок различает пустоту единым исходом, поэтому причины поясняет этот
сервис: наличие интервалов проверяется по участникам через пакетную
выборку `drafts.list_intervals_by_member` (интервалы принадлежат
участникам, и пустой словарь-группировка не означает «интервалов нет»).
"""

from sqlalchemy.orm import Session

from app.common.services.plural import plural
from app.scheduling.models.schedule_draft import ScheduleDraft
from app.scheduling.services import availability
from app.scheduling.services.drafts import list_intervals_by_member, member_student_ids

# Подпись горизонта: она объясняет, какие недели проверены.
HORIZON_LABEL = "4 недели со следующего понедельника"

INITIAL_HINT = "Нажмите «Подобрать окна», чтобы увидеть варианты"
NO_INTERVALS = "Сначала добавьте интервалы доступности"
NO_WINDOWS = "Окон не нашлось — ослабьте интервалы или расширьте рабочее время"

# Состояния секции для шаблона: подсказка, пусто без интервалов,
# пусто с интервалами, результат.
STATE_HINT = "hint"
STATE_NO_INTERVALS = "no-intervals"
STATE_EMPTY = "empty"
STATE_RESULT = "result"


def shortfall_label(found: int, needed: int) -> str:
    """Строка неполного набора: «Найдено 2 из 3 занятий в неделю».

    После «из N» существительное стоит в родительном падеже: «из 1 занятия»,
    «из 2 занятий», «из 21 занятия». Поэтому в `plural` передаются формы
    родительного падежа, а не именительного («занятие» дало бы «из 3 занятия»).
    """
    word = plural(needed, "занятия", "занятий", "занятий")
    return f"Найдено {found} из {needed} {word} в неделю"


def windows_context(
    db: Session, draft: ScheduleDraft, *, run: bool = False
) -> dict:
    """Контекст секции окон; движок вызывается только при `run=True`.

    Горизонт показывается лишь там, где подбор реально применён: пустой
    результат с интервалами и непустой результат. Ширина дня в контекст
    не попадает — это внутренняя метрика ранжирования.
    """
    if not run:
        return {
            "draft": draft,
            "windows_state": STATE_HINT,
            "windows_hint": INITIAL_HINT,
        }

    slots = availability.plan_windows(db, draft)

    # Кнопка «Создать занятия» видна только при непустом составе: группа
    # без участников из окна не создаётся (TOCRM-83).
    has_members = bool(member_student_ids(db, draft.id))

    if not slots:
        if not any(list_intervals_by_member(db, draft.id).values()):
            return {
                "draft": draft,
                "windows_state": STATE_NO_INTERVALS,
                "windows_empty": NO_INTERVALS,
                "windows_can_create": False,
            }
        return {
            "draft": draft,
            "windows_state": STATE_EMPTY,
            "windows_empty": NO_WINDOWS,
            "windows_horizon": HORIZON_LABEL,
            "windows_can_create": False,
        }

    shortfall = None
    if len(slots) < draft.lessons_per_week:
        shortfall = shortfall_label(len(slots), draft.lessons_per_week)

    return {
        "draft": draft,
        "windows_state": STATE_RESULT,
        "windows_slots": slots,
        "windows_horizon": HORIZON_LABEL,
        "windows_shortfall": shortfall,
        "windows_can_create": has_members,
    }
