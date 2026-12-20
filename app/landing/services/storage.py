"""Хранилище лендингов на диске: файлы, без веба и без базы.

Раскладка каталога `LANDING_ROOT` плоская — «каталог на лендинг»:

```
landing/
  main/                 главный лендинг → GET /
    draft.html          черновик (пишет редактор, показывает предпросмотр)
    index.html          опубликованная страница
    index.prev.html     бэкап прошлой публикации
    meta.json           слаг, название, шаблон, время создания
  <slug>/               курсовой лендинг → GET /lp/<slug>
    … те же файлы …
  assets/<uuid>.<ext>   общий пул картинок, публично /landing-assets/...
```

Почему диск, а не `FILES_*`/S3: HTML лендинга — обычный файл, а публичная
отдача не должна зависеть от бэкенда загрузок. Раскладка плоская, потому
что `assets/` уже лежит в корне и менять адреса `/landing-assets/...` в
опубликованных страницах нельзя; конфликт имён закрывают резервы слагов
`main`, `assets` и `lp` (`app/landing/services/slug.py`).

Каталоги создаются лениво, при первой записи: чтения на пустом корне
отвечают «нет» без исключений, поэтому свежая установка не требует
подготовки каталога. Исключение — ленивая миграция старой раскладки: файлы
`draft.html`, `index.html` и `index.prev.html` из корня переносятся в
`main/` при первом обращении к хранилищу (`migrate_legacy_layout`).

Запись идёт через временный файл и `os.replace` — атомарная замена не
оставляет половину страницы под итоговым именем, если процесс упал посреди
записи (тот же приём, что в локальном хранилище файлов).

Имя ассета генерирует сервер: `uuid4` и расширение исходного файла.
Пользовательское имя в путь не попадает — только расширение из allowlist,
поэтому обход каталога через имя файла невозможен.
"""

import json
import logging
import os
import re
import shutil
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

try:
    import fcntl
except ImportError:  # pragma: no cover — Windows
    fcntl = None  # type: ignore[assignment]

from app.config import settings
from app.landing.services.landing_meta import (
    DEFAULT_TEMPLATE_ID,
    MAIN_SLUG,
    MAIN_TITLE,
    LandingMeta,
)
from app.landing.services.slug import (
    validate_slug,
    validate_title,
)
from app.tutor.services.clock import as_utc, utcnow

# Логгер модуля — по образцу `mail` и `gcalendar`: интеграционные события
# (миграция раскладки, битая мета) видны без настройки корневого логгера.
logger = logging.getLogger("landing")

# Имена файлов старой раскладки: лежали прямо в корне `LANDING_ROOT`.
LEGACY_FILE_NAMES = ("draft.html", "index.html", "index.prev.html")

# Маркер завершённой миграции. Остатки старых файлов, оставленные из-за
# конфликта, больше не переносятся: иначе после `unpublish()` следующее
# обращение к хранилищу вернуло бы снятую публикацию из корня.
MIGRATION_MARKER_NAME = ".legacy-migrated"

# Ошибка занятого слага: каталог с таким именем уже есть в корне.
ERROR_SLUG_TAKEN = "Этот слаг уже занят — выберите другой."

# Смена слага на тот же самый: действие бессмысленно, диск не меняется.
ERROR_SLUG_UNCHANGED = "Слаг не изменился"

# Действие адресовано лендингу, которого нет (или каталогу без читаемой меты).
ERROR_LANDING_NOT_FOUND = "Лендинг не найден."

# Расширения картинок, которые принимает редактор. Список совпадает с
# маршрутом отдачи ассетов (`app/landing/views/assets.py`): сохранить файл,
# который потом нельзя открыть по ссылке, бессмысленно.
ALLOWED_ASSET_EXTENSIONS = frozenset({"png", "jpg", "jpeg", "gif", "webp", "svg"})

# Имя ассета, которое принимает публичный маршрут: `uuid4` и расширение из
# allowlist. Шаблон строгий — он же защита от обхода каталога: точки,
# слэши и прочий пользовательский ввод в имя не проходят.
ASSET_NAME_PATTERN = (
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
    r"\.(png|jpe?g|gif|webp|svg)$"
)
_ASSET_NAME_RE = re.compile(ASSET_NAME_PATTERN)

# Начало файла растрового формата. Расширению из allowlist должен
# соответствовать реальный формат: `photo.png` с текстом внутри — не
# картинка, и браузер показал бы её битой. SVG сюда не входит: это текст,
# сигнатуры у него нет, а модель доверия та же, что у правки HTML.
_RASTER_SIGNATURES = {
    "png": (b"\x89PNG\r\n\x1a\n",),
    "jpg": (b"\xff\xd8\xff",),
    "jpeg": (b"\xff\xd8\xff",),
    "gif": (b"GIF87a", b"GIF89a"),
}


def is_asset_name(name: str) -> bool:
    """True, если имя похоже на сгенерированное `save_asset`."""
    return _ASSET_NAME_RE.fullmatch(name) is not None


def is_valid_asset_content(filename: str, content: bytes) -> bool:
    """True, если содержимое соответствует расширению картинки.

    Проверяются магические байты растров; SVG принимается по расширению и
    непустому телу. Пустой файл невалиден для любого формата: открыть его
    как картинку нельзя.
    """
    if not content:
        return False

    extension = Path(filename).suffix.lstrip(".").lower()
    if extension == "svg":
        return True
    if extension == "webp":
        return (
            len(content) >= 12
            and content.startswith(b"RIFF")
            and content[8:12] == b"WEBP"
        )
    signatures = _RASTER_SIGNATURES.get(extension)
    if signatures is None:
        return False
    return content.startswith(signatures)


class LandingStorage:
    """Файлы одного лендинга в `root/<slug>`; каталог создаётся при записи.

    Ассеты общие для всех лендингов и лежат в `root/assets`: картинка,
    вставленная в курсовую страницу, не должна дублироваться в каждом
    каталоге. Публичный адрес ассета от слага не зависит.
    """

    draft_name = "draft.html"
    index_name = "index.html"
    prev_name = "index.prev.html"
    meta_name = "meta.json"
    assets_dirname = "assets"

    def __init__(self, root: str | Path, slug: str = MAIN_SLUG) -> None:
        self.root = Path(root).expanduser().resolve()
        self.slug = slug

    # --- Пути -------------------------------------------------------------

    @property
    def landing_dir(self) -> Path:
        """Каталог этого лендинга: `root/main` или `root/<slug>`."""
        return self.root / self.slug

    @property
    def draft_path(self) -> Path:
        """Черновик страницы."""
        return self.landing_dir / self.draft_name

    @property
    def index_path(self) -> Path:
        """Опубликованная страница — её отдаёт `GET /` или `/lp/<slug>`."""
        return self.landing_dir / self.index_name

    @property
    def prev_path(self) -> Path:
        """Бэкап прошлой публикации; при `unpublish` не трогается."""
        return self.landing_dir / self.prev_name

    @property
    def meta_path(self) -> Path:
        """Мета лендинга: слаг, название, шаблон и время создания."""
        return self.landing_dir / self.meta_name

    @property
    def assets_dir(self) -> Path:
        """Общий каталог картинок всех лендингов."""
        return self.root / self.assets_dirname

    def asset_path(self, name: str) -> Path:
        """Путь ассета по имени; имя с разделителями — `ValueError`.

        Имя формирует сервер, но проверка стоит у последней границы, где
        строка превращается в путь на диске (как в локальном хранилище
        файлов): запрос `/landing-assets/...` приходит извне.
        """
        if (
            not name
            or name in {".", ".."}
            or "/" in name
            or "\\" in name
            or "\x00" in name
        ):
            raise ValueError(f"Недопустимое имя ассета: {name!r}")
        return self.assets_dir / name

    # --- Мета -------------------------------------------------------------

    def default_meta(self) -> LandingMeta:
        """Мета главного лендинга по умолчанию (без файла и времени)."""
        return LandingMeta(
            slug=MAIN_SLUG,
            title=MAIN_TITLE,
            template=DEFAULT_TEMPLATE_ID,
            created_at=None,
        )

    def read_meta(self) -> LandingMeta | None:
        """Мета лендинга; `None` — меты нет или она невалидна.

        Для главного лендинга `None` не возвращается: без файла или с битым
        файлом он берёт мету по умолчанию, иначе `/` пропал бы из-за
        повреждённого `meta.json`. Курсовой лендинг без читаемой меты
        считается несуществующим, а его файлы не трогаются — каталог мог
        положить человек.
        """
        fallback = self.slug == MAIN_SLUG
        try:
            data = json.loads(self.meta_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            if fallback:
                return self.default_meta()
            logger.warning(
                "У лендинга «%s» нет meta.json — запись пропущена", self.slug
            )
            return None
        except (OSError, ValueError):
            return self._broken_meta()

        if not isinstance(data, dict):
            return self._broken_meta()
        title = data.get("title")
        template = data.get("template")
        if (
            not isinstance(title, str)
            or not title.strip()
            or not isinstance(template, str)
            or not template.strip()
        ):
            return self._broken_meta()

        stored_slug = data.get("slug")
        if isinstance(stored_slug, str) and stored_slug != self.slug:
            # Побеждает имя каталога: слаг — это адрес и путь, а поле в
            # мете справочное (его перепишет TOCRM-77 при смене слага).
            logger.warning(
                "meta.json лендинга «%s» указывает слаг «%s» — использую "
                "имя каталога",
                self.slug,
                stored_slug,
            )

        return LandingMeta(
            slug=self.slug,
            title=title,
            template=template,
            created_at=self._created_at(data.get("created_at")),
        )

    def write_meta(self, meta: LandingMeta) -> LandingMeta:
        """Записывает мету атомарно; без времени — фиксирует текущий момент."""
        created_at = meta.created_at or utcnow()
        stored = replace(meta, slug=self.slug, created_at=created_at)
        payload = {
            "slug": stored.slug,
            "title": stored.title,
            "template": stored.template,
            "created_at": created_at.isoformat(),
        }
        self._write_atomic(
            self.meta_path,
            json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8"),
        )
        return stored

    def _created_at(self, raw: object) -> datetime:
        """`created_at` из меты; нет или не разбирается — время файла."""
        if isinstance(raw, str):
            try:
                return as_utc(datetime.fromisoformat(raw))
            except ValueError:
                pass
        return self._meta_mtime()

    def _meta_mtime(self) -> datetime:
        """Время изменения `meta.json` в UTC — запасное «время создания»."""
        try:
            stamp = self.meta_path.stat().st_mtime
        except OSError:
            return utcnow()
        return datetime.fromtimestamp(stamp, UTC)

    def _broken_meta(self) -> LandingMeta | None:
        """Мета по умолчанию для главного и `None` для курсового + WARNING."""
        if self.slug == MAIN_SLUG:
            logger.warning(
                "meta.json главного лендинга повреждён — беру мету "
                "по умолчанию"
            )
            return self.default_meta()
        logger.warning(
            "meta.json лендинга «%s» повреждён — запись пропущена", self.slug
        )
        return None

    def _ensure_meta(self) -> None:
        """Пишет `meta.json` главного лендинга при первой записи.

        Курсовые лендинги получают мету при создании (`create_landing`):
        дописывать её здесь значило бы придумывать название молча.
        """
        if self.slug != MAIN_SLUG or self.meta_path.is_file():
            return
        self.write_meta(self.default_meta())

    # --- Черновик ---------------------------------------------------------

    def has_draft(self) -> bool:
        """Есть ли черновик страницы."""
        return self.draft_path.is_file()

    def read_draft_html(self) -> str | None:
        """HTML черновика; файла нет — `None`, а не исключение."""
        try:
            return self.draft_path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None

    def save_draft(self, html: str) -> None:
        """Сохраняет черновик; каталог создаётся при первой записи."""
        self._ensure_meta()
        self._write_atomic(self.draft_path, html.encode("utf-8"))

    # --- Публикация -------------------------------------------------------

    def has_published(self) -> bool:
        """Есть ли опубликованная страница."""
        return self.index_path.is_file()

    def publish(self) -> bool:
        """Публикует черновик: `index.html` → `index.prev.html`, затем копия.

        Черновик остаётся на месте: редактор продолжает показывать
        предпросмотр и править страницу после публикации. Бэкап
        перезаписывается — хранится ровно одна прошлая версия.

        Возвращает `False`, если публиковать нечего (черновика нет).
        """
        if not self.has_draft():
            return False
        self._ensure_meta()
        if self.has_published():
            self._write_atomic(self.prev_path, self.index_path.read_bytes())
        self._write_atomic(self.index_path, self.draft_path.read_bytes())
        return True

    def unpublish(self) -> None:
        """Убирает страницу с публикации; бэкап и черновик не трогаются."""
        self.index_path.unlink(missing_ok=True)

    # --- Ассеты -----------------------------------------------------------

    def list_assets(self) -> list[str]:
        """Имена файлов в `assets/`; каталога нет — пустой список."""
        if not self.assets_dir.is_dir():
            return []
        return sorted(
            path.name for path in self.assets_dir.iterdir() if path.is_file()
        )

    def save_asset(self, filename: str, content: bytes) -> str:
        """Сохраняет картинку под сгенерированным именем и возвращает его.

        Расширение берётся из исходного имени (регистр нормализуется), а
        основа — `uuid4`: одинаковые `photo.png` не перезаписывают друг
        друга, а имя из формы не попадает в путь.
        """
        extension = Path(filename).suffix.lstrip(".").lower()
        if extension not in ALLOWED_ASSET_EXTENSIONS:
            raise ValueError(
                f"Недопустимое расширение ассета: {filename!r}"
            )
        name = f"{uuid4()}.{extension}"
        self._write_atomic(self.asset_path(name), content)
        return name

    def remove_asset(self, name: str) -> None:
        """Удаляет ассет; отсутствующий файл — не ошибка."""
        self.asset_path(name).unlink(missing_ok=True)

    # --- Запись -----------------------------------------------------------

    def _write_atomic(self, path: Path, data: bytes) -> None:
        """Пишет файл через временный файл и атомарную замену."""
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
        try:
            tmp.write_bytes(data)
            os.replace(tmp, path)
        finally:
            # Оборванная запись не должна оставлять мусор в каталоге.
            tmp.unlink(missing_ok=True)


def _storage_root() -> Path:
    """Текущий корень лендингов из настроек — разрешённый путь."""
    return Path(settings.landing_root).expanduser().resolve()


@contextmanager
def _migration_lock(base: Path):
    """Межпроцессная блокировка миграции на каталоге `LANDING_ROOT`.

    Блокируем дескриптор самого каталога, а не файл-замок: так на пустом
    корне не появляется лишних файлов, а `flock` сериализует воркеров
    между процессами. На платформах без `fcntl` блокировка вырождается,
    но остаётся повторная проверка маркера внутри критической секции.
    """
    if fcntl is None:
        yield
        return
    fd = os.open(base, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def migrate_legacy_layout(root: str | Path) -> None:
    """Переносит файлы старой раскладки из корня в `main/`.

    Ленивая миграция: вызывается при каждом обращении к хранилищу, но
    выходит сразу, если в корне нет `draft.html`, `index.html` или
    `index.prev.html`. Пустой корень не создаётся, повторный запуск ничего
    не делает — так переживают параллельный старт воркеров и перезапуск.

    `os.replace` внутри одного корня атомарен, поэтому промежуточного
    состояния с двумя копиями нет; `FileNotFoundError` на источнике значит,
    что файл уже перенёс параллельный воркер, и не считается ошибкой.
    Конфликт (`main/<файл>` уже существует) не перезаписывает данные:
    файл корня остаётся на месте, в лог идёт `WARNING`.

    После файлов и меты ставит маркер `.legacy-migrated`, который отличает
    остатки конфликта от ещё не перенесённых файлов. Маркер проверяется
    повторно уже под межпроцессной блокировкой: воркер, задержавшийся до
    её получения после чужой миграции и `unpublish()`, не должен вернуть
    снятую публикацию из конфликтного файла в корне. При ручном откате на
    старую версию маркер нужно удалить, иначе повторное обновление не
    подхватит вернувшиеся в корень файлы.
    """
    base = Path(root).expanduser().resolve()
    if (base / MIGRATION_MARKER_NAME).is_file():
        # Быстрый путь для уже мигрированной установки: не берём блокировку
        # на каждом запросе. Под блокировкой маркер будет проверен ещё раз.
        return
    if not base.is_dir():
        return

    with _migration_lock(base):
        if (base / MIGRATION_MARKER_NAME).is_file():
            return
        _migrate_legacy_layout_locked(base)


def _migrate_legacy_layout_locked(base: Path) -> None:
    """Перенос файлов старой раскладки под захваченной блокировкой."""
    sources = [
        base / name for name in LEGACY_FILE_NAMES if (base / name).is_file()
    ]
    storage = LandingStorage(base, MAIN_SLUG)
    # Прерванная миграция могла уже перенести все файлы, но не успеть
    # записать мету и маркер: тогда источников нет, а `main/` уже создан.
    # Пустой корень (без `main/`) по-прежнему ничего не создаёт.
    if not sources and not storage.landing_dir.is_dir():
        return

    storage.landing_dir.mkdir(parents=True, exist_ok=True)
    for source in sources:
        target = storage.landing_dir / source.name
        if target.exists():
            logger.warning(
                "Миграция лендинга: %s уже есть в main/, файл в корне "
                "оставлен на месте",
                source.name,
            )
            continue
        try:
            os.replace(source, target)
        except FileNotFoundError:
            # Источник забрал параллельный воркер — это не ошибка.
            continue
        logger.info("Миграция лендинга: %s перенесён в main/", source.name)

    # Мета пишется последней: иначе прерванная миграция выглядела бы
    # завершённой.
    if not storage.meta_path.exists():
        storage.write_meta(storage.default_meta())

    # Маркер завершённой миграции ставится только после всех файлов и меты:
    # прерванный запуск его не оставит и повторит перенос целиком, а
    # завершённый — больше не тронет оставшиеся в корне конфликтные файлы.
    (base / MIGRATION_MARKER_NAME).touch()


def get_landing(slug: str) -> LandingMeta | None:
    """Мета лендинга по слагу; `None` — лендинга нет.

    Главный лендинг существует всегда и без каталога; для `assets`, `lp`,
    неизвестных и невалидных имён лендинга нет.
    """
    if slug == MAIN_SLUG:
        return LandingStorage(_storage_root(), MAIN_SLUG).read_meta()
    if validate_slug(slug):
        return None
    return LandingStorage(_storage_root(), slug).read_meta()


def is_slug_taken(slug: str) -> bool:
    """True, если каталог с таким слагом уже есть в `LANDING_ROOT`.

    Проверяется именно каталог, а не только читаемая мета: занятое имя
    нельзя перезаписать, даже если каталог положили руками без `meta.json`.
    """
    if validate_slug(slug):
        return slug == MAIN_SLUG
    return (_storage_root() / slug).exists()


def list_landings() -> list[LandingMeta]:
    """Перечень лендингов: главный первым, курсовые — от новых к старым.

    Посторонние записи корня (`assets/`, скрытые имена с точки, файлы,
    имена не по правилам слага) пропускаются молча; каталог с валидным
    слагом без читаемой меты — с предупреждением (`read_meta`).
    """
    root = _storage_root()
    main_meta = LandingStorage(root, MAIN_SLUG).read_meta()
    courses: list[LandingMeta] = []
    if root.is_dir():
        for entry in root.iterdir():
            name = entry.name
            if (
                not entry.is_dir()
                or name.startswith(".")
                or name in (MAIN_SLUG, LandingStorage.assets_dirname)
                or validate_slug(name)
            ):
                continue
            meta = LandingStorage(root, name).read_meta()
            if meta is not None:
                courses.append(meta)
    # Стабильная сортировка: сначала по слагу, затем по времени создания —
    # при равном времени порядок остаётся алфавитным.
    courses.sort(key=lambda meta: meta.slug)
    courses.sort(
        key=lambda meta: meta.created_at or datetime.min.replace(tzinfo=UTC),
        reverse=True,
    )
    return [main_meta, *courses]


def create_landing(
    slug: str,
    title: str,
    template: str,
    *,
    draft_html: str | None = None,
) -> LandingMeta:
    """Создаёт каталог, мету и (если передан) черновик курсового лендинга.

    Правила слага и названия проверяются повторно, у самой записи: сервис
    вызывают и из формы TOCRM-74, и из тестов. `mkdir` без `exist_ok`
    превращает гонку двух одновременных созданий в ту же ошибку «слаг
    занят» вместо молчаливой перезаписи чужой меты.

    `draft_html` передаётся уже отрендеренным: ошибка шаблона случается до
    вызова и не оставляет на диске каталога и меты. Если запись черновика
    всё же сорвалась, только что созданный каталог удаляется целиком.
    """
    errors = validate_slug(slug) + validate_title(title)
    if errors:
        raise ValueError(errors[0])

    root = _storage_root()
    landing_dir = root / slug
    if landing_dir.exists():
        raise ValueError(ERROR_SLUG_TAKEN)

    root.mkdir(parents=True, exist_ok=True)
    try:
        landing_dir.mkdir(exist_ok=False)
    except FileExistsError:
        raise ValueError(ERROR_SLUG_TAKEN) from None

    meta = LandingMeta(
        slug=slug,
        title=title.strip(),
        template=template,
        created_at=utcnow(),
    )
    storage = LandingStorage(root, slug)
    try:
        saved = storage.write_meta(meta)
        if draft_html is not None:
            storage.save_draft(draft_html)
    except Exception:
        # Каталог создан этим вызовом, поэтому при сбое его можно убрать
        # целиком — на диске не остаётся полусозданного лендинга.
        shutil.rmtree(landing_dir, ignore_errors=True)
        raise
    return saved


def delete_landing(slug: str) -> None:
    """Удаляет каталог курсового лендинга целиком.

    Главный лендинг удалить нельзя (`main` — это `/`), а каталог без
    читаемой меты не считается лендингом: его мог положить человек, и
    `rmtree` по нему уничтожил бы чужие данные. Общий `assets/` лежит вне
    каталога лендинга и не трогается. После удаления слаг свободен, потому
    что `is_slug_taken` смотрит именно на существование каталога.
    """
    if slug == MAIN_SLUG or validate_slug(slug):
        raise ValueError(ERROR_LANDING_NOT_FOUND)
    storage = LandingStorage(_storage_root(), slug)
    if storage.read_meta() is None:
        raise ValueError(ERROR_LANDING_NOT_FOUND)
    shutil.rmtree(storage.landing_dir)


def rename_landing(old_slug: str, new_slug: str) -> LandingMeta:
    """Переносит каталог курсового лендинга на новый слаг.

    Каталог переезжает целиком (`os.rename` внутри одного корня), поэтому
    `draft.html`, `index.html` и `index.prev.html` сохраняются, а
    опубликованная страница сразу доступна по `/lp/<новый>`. `meta.json`
    переписывается уже в новом каталоге: `write_meta` берёт слаг из имени
    каталога и сохраняет название, шаблон и время создания.

    Занятость проверяется атомарно: целевой каталог создаётся через
    `mkdir(exist_ok=False)`. Это резервирует имя для нас и закрывает гонку,
    в которой параллельное создание успело сделать `mkdir`, но ещё не
    записало мету: `os.rename` на POSIX молча заменил бы пустой каталог, а
    `mkdir` падает с `FileExistsError`. Резерв пустой, поэтому последующий
    `rename` заменяет именно наш каталог, а не чужой. Если сам перенос
    сорвался, пустой резерв убирается. Совпадение с текущим слагом —
    отдельная ошибка «Слаг не изменился».
    """
    if old_slug == MAIN_SLUG or validate_slug(old_slug):
        raise ValueError(ERROR_LANDING_NOT_FOUND)

    root = _storage_root()
    old_storage = LandingStorage(root, old_slug)
    meta = old_storage.read_meta()
    if meta is None:
        raise ValueError(ERROR_LANDING_NOT_FOUND)

    errors = validate_slug(new_slug)
    if errors:
        raise ValueError(errors[0])
    if new_slug == old_slug:
        raise ValueError(ERROR_SLUG_UNCHANGED)

    new_dir = root / new_slug
    try:
        # Атомарный захват имени: между проверкой и `rename` каталог мог
        # появиться, а `os.rename` заменил бы пустой чужой каталог.
        new_dir.mkdir()
    except FileExistsError:
        raise ValueError(ERROR_SLUG_TAKEN) from None

    try:
        os.rename(old_storage.landing_dir, new_dir)
    except OSError:
        # Перенос не удался — убираем только что созданный пустой резерв.
        # Непустой каталог здесь означал бы чужую запись, его не трогаем.
        try:
            new_dir.rmdir()
        except OSError:
            pass
        raise ValueError(ERROR_SLUG_TAKEN) from None

    return LandingStorage(root, new_slug).write_meta(meta)


def get_storage(slug: str = MAIN_SLUG) -> LandingStorage:
    """Хранилище лендинга по текущей настройке `LANDING_ROOT`.

    Создаётся на каждый вызов, а не кэшируется: объект дешёвый, а тесты и
    владелец сервера меняют `settings.landing_root` без перезапуска
    процесса (в отличие от клиента S3 в модуле файлов). Перед сборкой
    хранилища запускается ленивая миграция старой раскладки.
    """
    root = _storage_root()
    migrate_legacy_layout(root)
    return LandingStorage(root, slug)
