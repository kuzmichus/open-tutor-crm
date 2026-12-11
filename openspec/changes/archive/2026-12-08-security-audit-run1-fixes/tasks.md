# Tasks: security-audit-run1-fixes

## 1. Medium-находки

- [x] 1.1 M1 Ссылка сброса только из `APP_BASE_URL`: `app/tutor/views/remember_password.py` — `_reset_url(token)` без `request`, путь при пустой настройке + WARNING; регресс-тесты «Host не попадает в ссылку» и «без APP_BASE_URL — путь» (test_remember_password.py; тест `test_email_mode_link_uses_request_base_when_no_app_base_url` переписать на инверсию)
- [x] 1.2 M2 Ревокация сессий репетитора: `SessionService.revoke_all(db, tutor_id)`; вызов в `reset_password.py` и `profile_security.py` в той же транзакции; регресс-тест «старая cookie после ротации → редирект на вход» для обоих путей
- [x] 1.3 M3 Пересчёт баланса: delete-ветка только для уроков не в статусе «Проведён» (`recalculate.py`); регресс-тест «списание completed-урока переживает выход из группы» + «осиротевшее списание planned-урока снимается»

## 2. Low-находки

- [x] 2.1 L1 `client_fingerprint` без User-Agent (`booking/services/rate_limit.py`); тест «ротация UA не обнуляет лимит»
- [x] 2.2 L2 Лимит активных ключей: `PasswordResetService.create` → `str | None`, `MAX_PENDING_PER_TUTOR = 5`; вьюха при `None` отвечает нейтрально без письма; тест лимита
- [x] 2.3 L2 Retention: `app/tutor/services/retention.py` (истёкшие `tutor_sessions` + погашенные/истёкшие ключи), `app/cabinet/services/retention.py` (истёкшие `StudentSession`/`ContactSession`), регистрация `tutor.retention`/`cabinet.retention` в `TASKS` (`app/common/services/cron.py`); тесты обоих заданий на идемпотентность
- [x] 2.4 L3 Origin-привязка: `is_cross_site(request)` в `app/common/access.py`; проверка в POST `/tutor/login`, `/student/login`, `/parent/login` — кросс-сайт даёт ответ как у неверных данных; тесты для трёх форм (кросс-сайт отклонён, без заголовков принят)
- [x] 2.5 L4 Dummy-hash: `_DUMMY_HASH` + verify на промахе в трёх login-вьюхах; тест «неизвестный идентификатор выполняет verify» (счётчик вызовов через monkeypatch)
- [x] 2.6 L5 Отзыв сессий кабинетов: `delete_student_sessions` / `delete_contact_sessions` без коммита; вызовы — архив (`archive_student.py`), смена пароля вручную (`access_save.py`), регистрация поверх входа (`registration.py`, `contact_registration.py`); логин архивного ученика отклоняется; тесты на каждое действие + изоляция
- [x] 2.7 L6 Атомарное погашение: `registration.py`/`contact_registration.py` — `UPDATE … WHERE used_at IS NULL` + rowcount, `IntegrityError` → `ERROR_EMAIL_TAKEN`; `password_reset.consume` → `bool`, вьюха откатывает при `False`; тесты гонки (последовательная имитация) и повторного использования ключа
- [x] 2.8 L7 `apply_to_series` без `db.commit()`; тесты `test_lesson_services.py` получают явный коммит; регресс-тест «отказ пересчёта не оставляет закоммиченных уроков серии»
- [x] 2.9 L8 `delete_group.py` вызывает `delete_homework_files` перед каскадом; тест «после удаления группы GET /files/{id} отвечает 404 и объект удалён»
- [x] 2.10 L9 `safe_csv_cell` в `app/common/services/csv_safe.py`; нейтрализация имени/email/телефона в `students_csv_text` и имён в `forecast_csv`; тесты `=`-payload для обоих экспортов + «отрицательный баланс не тронут»
- [x] 2.11 L10 `_target_student_name`/`_target_group_name` с `tutor_id`; тест «чужой UUID в форме создания с ошибкой рендерит пустое имя»

## 3. Документация и проверки

- [x] 3.1 README.md: поведение ротации пароля (выход на всех устройствах), лимит активных ключей, cron-задания retention, про `APP_BASE_URL` обязательность для кликабельных ссылок сброса
- [x] 3.2 CHANGELOG.md: секция с фиксами безопасности
- [x] 3.3 `openspec validate --changes` — дельты валидны
- [x] 3.4 `uv run pytest -n auto` — зелёный; `uvx ruff@0.15.20 check --select E9,F63,F7,F82` — чисто
- [x] 3.5 Отчёт владельцу про 6 needs-validation записей аудита (NV1–NV6) как рекомендации вне этого change'а
