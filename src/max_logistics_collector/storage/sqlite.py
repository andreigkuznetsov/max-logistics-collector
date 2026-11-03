"""Создание/проверка схемы до любых операций записи существующей БД."""

from functools import lru_cache
from pathlib import Path
import sqlite3

from .errors import (
    DatabaseNotFoundError, StorageBusyError, StorageError,
    UnsupportedSchemaError, ValidationError,
)
from .schema import DDL, SCHEMA_VERSION


def _schema(connection: sqlite3.Connection) -> list[tuple]:
    return connection.execute(
        "SELECT type, name, tbl_name, sql FROM sqlite_schema ORDER BY type, name"
    ).fetchall()


@lru_cache(maxsize=1)
def _expected_schema() -> list[tuple]:
    connection = sqlite3.connect(":memory:", autocommit=True)
    try:
        if connection.execute("SELECT json_valid('{}'), json_type('[]')").fetchone() != (1, "array"):
            raise StorageError("SQLite не поддерживает необходимые JSON-функции.")
        for statement in DDL:
            connection.execute(statement)
        return _schema(connection)
    finally:
        connection.close()


def _check_schema(connection: sqlite3.Connection, *, check_journal_mode: bool = True) -> bool:
    """True для пустой БД; чужую/более новую/изменённую схему не исправляем."""
    version = connection.execute("PRAGMA user_version").fetchone()[0]
    actual = _schema(connection)
    if version == 0 and not actual:
        return True
    if version != SCHEMA_VERSION or actual != _expected_schema():
        raise UnsupportedSchemaError("Неподдерживаемая версия или структура SQLite-БД.")
    if check_journal_mode and connection.execute("PRAGMA journal_mode").fetchone()[0] != "delete":
        raise UnsupportedSchemaError("Поддерживается только DELETE journal.")
    if connection.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
        raise UnsupportedSchemaError("Нарушена целостность SQLite-БД.")
    if connection.execute("PRAGMA foreign_key_check").fetchall():
        raise UnsupportedSchemaError("Нарушены внешние ключи SQLite-БД.")
    return False


def _check_sidecars(path: Path) -> None:
    if any(Path(str(path) + suffix).exists() for suffix in ("-journal", "-wal", "-shm")):
        raise StorageBusyError("Рядом с БД есть журнал/WAL; автоматическое восстановление запрещено.")


def _preflight(path: Path) -> bool:
    """Проверить приватный снимок без открытия исходного файла через SQLite.

    Требуется неподвижный исходный файл без журналов и активного писателя.
    Файловое чтение само по себе не даёт согласованный снимок изменяемой БД.
    """
    image = path.read_bytes()
    if image.startswith(b"SQLite format 3\x00") and image[18:20] != b"\x01\x01":
        # Read/write format versions: 1 — rollback journal, 2 — WAL.
        raise UnsupportedSchemaError("Поддерживается только rollback-формат SQLite, не WAL.")
    snapshot = sqlite3.connect(":memory:", autocommit=True)
    try:
        if image:
            if not hasattr(snapshot, "deserialize"):
                raise StorageError("Сборка sqlite3 не поддерживает проверку снимка в памяти.")
            snapshot.deserialize(image)
        # Память имеет journal_mode=memory; формат исходника проверен по заголовку.
        return _check_schema(snapshot, check_journal_mode=False)
    except sqlite3.DatabaseError as exc:
        raise UnsupportedSchemaError("Повреждённый или неподдерживаемый снимок SQLite-БД.") from exc
    finally:
        snapshot.close()


def _initialize(connection: sqlite3.Connection) -> None:
    for statement in DDL:
        connection.execute(statement)
    connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")


class Store:
    """Владеет соединением. Публичных операций записи сообщений пока нет."""

    def __init__(self, connection: sqlite3.Connection):
        self._connection = connection

    def close(self) -> None:
        """Закрыть соединение; незавершённая SQL-транзакция откатывается."""
        self._connection.close()

    def __enter__(self) -> "Store":
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self.close()


def open_store(path: str | Path, create: bool = False) -> Store:
    """Открыть локальную БД; create разрешает создание файла/схемы, не перезапись."""
    if (not isinstance(path, (str, Path)) or not str(path)
            or "\x00" in str(path) or type(create) is not bool):
        raise ValidationError("Ожидаются путь к файлу и логический параметр create.")
    target = Path(path).absolute()
    if str(target).startswith(("\\\\", "//")) or target.name == ":memory:":
        raise ValidationError("Требуется файл на локальном диске.")
    connection = None
    try:
        _expected_schema()  # Проверка доступности STRICT/JSON в памяти, до создания файла.
        _check_sidecars(target)
        existed = target.exists()
        if existed:
            empty = _preflight(target)
            if empty and not create:
                raise UnsupportedSchemaError("Пустой файл не содержит схему хранилища.")
        elif not create:
            raise DatabaseNotFoundError("SQLite-БД отсутствует; создание не разрешено.")

        # Режим rw не создаёт пропавший между проверками существующий файл.
        # Новое имя резервируется через x, чтобы не открыть чужой файл в гонке создания.
        if not existed:
            with target.open("xb"):
                pass
        _check_sidecars(target)
        connection = sqlite3.connect(
            target.as_uri() + "?mode=rw", uri=True, autocommit=True, timeout=5.0,
        )
        connection.execute("PRAGMA foreign_keys = ON")
        if connection.execute("PRAGMA foreign_keys").fetchone()[0] != 1:
            raise StorageError("SQLite не включила внешние ключи.")
        connection.execute("BEGIN IMMEDIATE")
        try:
            empty = _check_schema(connection)  # Повторная проверка под write-lock.
            if empty:
                if not create:
                    raise UnsupportedSchemaError("БД не содержит схему хранилища.")
                _initialize(connection)
            connection.execute("COMMIT")
        except BaseException:
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            raise
        # journal_mode никогда не переключается у неподдерживаемой БД.
        if connection.execute("PRAGMA journal_mode").fetchone()[0] != "delete":
            raise UnsupportedSchemaError("Поддерживается только DELETE journal.")
        connection.execute("PRAGMA synchronous = FULL")
        return Store(connection)
    except sqlite3.Error as exc:
        if connection is not None:
            connection.close()
        code = getattr(exc, "sqlite_errorcode", 0) & 0xFF
        if code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            raise StorageBusyError("SQLite-БД занята.") from exc
        if code in (sqlite3.SQLITE_NOTADB, sqlite3.SQLITE_CORRUPT):
            raise UnsupportedSchemaError("Повреждённый или посторонний файл SQLite.") from exc
        raise StorageError("Ошибка открытия или инициализации SQLite-БД.") from exc
    except OSError as exc:
        if connection is not None:
            connection.close()
        raise StorageError("Недоступен путь SQLite-БД.") from exc
    except BaseException:
        if connection is not None:
            connection.close()
        raise
