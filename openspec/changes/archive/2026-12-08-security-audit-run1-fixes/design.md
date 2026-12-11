# Design: security-audit-run1-fixes

Контекст: аудит run-1 (реф. 8ae67c2) — 13 подтверждённых находок, фикс-планы
в `findings.json` аудита. Решения ниже фиксируют, как находка ложится в
существующие правила проекта (AGENTS.md), и где план аудита уточнён.

## D1. Домен ссылок писем — только `APP_BASE_URL` (medium)

`_reset_url(request, token)` перестаёт принимать `request`: сигнатура
`_reset_url(token)`. При пустом `APP_BASE_URL` возвращается путь
`/tutor/reset-password?key=…` без домена, в лог пишется WARNING (логгер
`mail`) — ветка mail-off (владелец берёт ссылку из лога) сохраняется, 500
не возникает. Ловушка: в mail-off ссылка без домена неудобна для владельца —
это осознанный компромисс аудита; подсказка о настройке `APP_BASE_URL` в том
же логе.

## D2. Ревокация сессий репетитора (medium)

`SessionService.revoke_all(db, tutor_id)` — `DELETE … WHERE tutor_id = …`
**без коммита**: транзакция принадлежит вызывающей вьюхе (правило «коммит
делает вьюха»). Вызывается в обоих путях ротации пароля
(`reset_password.py`, `profile_security.py`) до единственного `db.commit()`.
Побочный эффект — текущая сессия тоже отзывается: после смены пароля
репетитор попадает на страницу входа. Это поведение OWASP ASVS 3.3.3 и
осознанное: разбиение «отозвать все, кроме текущей» не даёт гарантии
(какая сессия «текущая», если ротация выполнена по ключу сброса анонимно?).

## D3. Delete-ветка пересчёта (medium)

Удаление списания по `lesson_id` допустимо только если урока с этим id нет
в статусе «Проведён». Реализация: одна выборка `SELECT id, status FROM lessons
WHERE id IN (…)` по id списаний ученика; delete — только для строк, чей
статус ≠ `COMPLETED_STATUS`. Удалённые уроки не попадают в выборку, но их
списания уже сняты каскадом FK — ветка их не встречает. Docstring
`student_completed_lessons` обновляется: «безопасно» теперь держится не
«recalculate не удаляет», а явным ограничением delete-ветки.

## D4. Отпечаток клиента лимита заявок (low)

`client_fingerprint(request)` возвращает только адрес сокета. Альтернативы
отвергнуты: глобальный потолок активных заявок добавлять не будем — это
новое ограничение для легитимных клиентов, а находка закрывается ключом.
Tradeoff: клиенты за одним NAT делят счётчик одного окна (лимит per-slot,
окно 10 минут) — приемлемо для self-hosted, описано в docstring.

## D5. Лимит активных ключей сброса + retention (low)

`PasswordResetService.create` возвращает `str | None`: при
`MAX_PENDING_PER_TUTOR = 5` активных (не использованных, не истёкших) ключей
новый не создаётся, вьюха отвечает тем же нейтральным текстом и письмо не
отправляет. Retention — два новых задания cron (без коммита внутри, runner
коммитит; идемпотентность — отбор по «сейчас»):

- `tutor.retention` (`app/tutor/services/retention.py`): истёкшие
  `tutor_sessions`, ключи сброса (истёкшие **и** использованные).
- `cabinet.retention` (`app/cabinet/services/retention.py`): истёкшие
  `StudentSession` и `ContactSession`.

Приглашения кабинетов не чистятся: одна строка на ученика/контакт, роста нет.

## D6. Origin-привязка login-POST (low)

Общий хелпер в `app/common/access.py`: `is_cross_site(request) -> bool`.
Логика: `Origin` отсутствует и `Referer` отсутствует → не кросс-сайтовый
(прямые клиенты, тесты); иначе кросс-сайтовый, если ни один из заголовков
не содержит `Host` запроса. Три login-вьюхи при кросс-сайте отвечают тем же
рендером с `INVALID_CREDENTIALS` — нейтрально, без раскрытия причины.
SameSite=Lax остаётся; хелпер закрывает именно login CSRF, где ambient
credential не нужен.

## D7. Тайминговое выравнивание (low)

`_DUMMY_HASH = PasswordHasher().hash(secrets.token_urlsafe(32))` на уровне
модуля (один PBKDF2 600k при импорте — приемлемо). На промахе поиска
access/`tutor` выполняется `_hasher.verify(password, _DUMMY_HASH)` перед
общей ошибкой. Охват: `/tutor/login`, `/student/login`, `/parent/login`
(NV4 аудита закрывается тем же патчем). Архивная проверка ученика — после
verify, чтобы тайминги не расходились.

## D8. Отзыв сессий кабинетов (low)

- `app/cabinet/services/sessions.py` → `delete_student_sessions(db, student_id)`
  (без коммита); `app/cabinet/services/contact_sessions.py` →
  `delete_contact_sessions(db, contact_id)`.
- Вызовы: архивирование (`archive_student.py` — только при уходе в архив),
  ручная смена пароля (`access_save.py` — вьюха, после успешного
  `save_access` при непустом пароле и существующем входе), регистрация
  поверх существующего входа (`registration.py`, `contact_registration.py`).
- `/student/login`: статус ученика проверяется после verify; «archived» →
  та же общая ошибка. У контактов статуса нет — только отзыв сессий.

## D9. Атомарное погашение токенов (low)

- `registration.py` / `contact_registration.py`: вместо присваивания
  `invite.used_at` — `UPDATE … WHERE token = :t AND used_at IS NULL`,
  при `rowcount != 1` → `db.rollback()` и `ERROR_LINK_INVALID`; коммит
  обёрнут в `try/except IntegrityError` → `ERROR_EMAIL_TAKEN` (UNIQUE
  email как страховка гонки).
- `password_reset.consume` возвращает `bool` (rowcount == 1); вьюха
  `reset_password.py` при `False` откатывает транзакцию и показывает
  недействительную ссылку.

## D10. Серия без mid-commit (low)

`apply_to_series` теряет `db.commit()` (контракт `lesson_writer` /
`charges` восстанавлен). Единственный коммит — вьюха `update.py` после
`sync_lesson_charges` (уже так написана). Тесты `test_lesson_services.py`,
читающие результат из новой сессии, получают явный `db.commit()` после
вызова сервиса.

## D11. Файлы ДЗ при удалении группы (low)

`delete_group.py` звать `delete_homework_files(db, [lesson.id …])` после
удаления событий Google и перед `delete_group` — тот же порядок, что у
одиночного урока и серии (`lesson_remover`).

## D12. CSV-нейтрализация (low)

Хелпер `safe_csv_cell(value)` в новом `app/common/services/csv_safe.py`
(общий — чтобы `finance` не тянул зависимость от `stats`). Префиксы
`= + - @` и табуляция → апостроф. Применяется только к текстовым ячейкам
(имя, email, телефон в `students.csv`; имя и «Ожидание» в `forecast.csv`);
числовые колонки не трогаются — отрицательный баланс легален.

## D13. Имена цели формы урока (low)

`_target_student_name` / `_target_group_name` принимают `tutor_id` и
фильтруют выборку по нему; оба call-site (edit-ветка и create-ветка)
передают `tutor.id`. Для edit-ветки фильтр избыточен (цель уже валидна),
но делает хелперы безопасными по контракту.

## Риски

- Тесты, закрепляющие старое поведение: `test_email_mode_link_uses_request_base_when_no_app_base_url`
  (переписывается на инверсию), mass-update тесты с внутренним коммитом,
  тесты `test_cabinet_services` про повторное приглашение. Правятся вместе
  с кодом.
- Cookie `secure` (NV2) не включается: деплой-решение владельца; зафиксировано
  в отчёте, не в этом change'е.
- Прогон `pytest -n auto` должен остаться зелёным; миграций нет.
