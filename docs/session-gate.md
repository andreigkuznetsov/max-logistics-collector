# P1: session/maintenance gate и Windows freeze POC

Реализовано в этом PR, проверено 04.11.2026 только на Windows 10 x64
10.0.19045, CPython 3.14.10 AMD64, SQLite 3.50.4. Server 2019/2022,
RDP/logoff, настоящий запуск планировщиком, разные Windows sessions и SID
не проверены. Согласованные границы: [maintenance-протокол](recovery-control.md),
[план P1–P6](recovery-design.md). Это не SQLite recovery.

## Публичный низкоуровневый API

Модуль `max_logistics_collector.access` не создаёт файлов при импорте.

| API | Результат и ошибки |
| --- | --- |
| `session_gate(*, mode='session', timeout=5.0, profile_dir=None)` | Context manager, возвращает SessionToken; mode=session/maintenance; конечный неотрицательный timeout в секундах, иначе ValueError |
| `SessionToken.mode` | Текущий логический режим |
| `SessionToken.resume_session()` | Только активный maintenance → session, тот же handle/lock; иначе RuntimeError |
| `freeze_files(path)` | Экспериментальный context manager → FrozenFiles; ошибка отсутствующего main/доступа/sharing передаётся как OSError |
| `FrozenFiles.absent` | Кортеж отсутствовавших sidecars, не резервирование их имён |
| `FrozenFiles.read_bytes(path)` | Чтение удерживаемого handle от текущей позиции до EOF, однократное полное чтение каждого файла; после context использовать нельзя |

Без Windows API возвращается OSError. Gate по умолчанию использует постоянный
`%LOCALAPPDATA%\max-logistics-collector\access.lock`. Каталог создаётся явно при
входе, lock-file не удаляется. Это один общий профиль SID, а не lock по пути БД.
`profile_dir` — seam для тестов/встраивания; штатные будущие entrypoints обязаны
использовать один default-профиль, иначе взаимное исключение не обеспечивается.
Отсутствующий LOCALAPPDATA — ошибка конфигурации (KeyError), без fallback в cwd.

GENERIC_READ/WRITE + FILE_SHARE_READ/WRITE, без FILE_SHARE_DELETE, OPEN_ALWAYS;
LockFileEx exclusive/fail-immediately на байте 0 длины 1. Сначала попытка сразу,
затем monotonic deadline и повтор каждые ≤20 ms до timeout; занятость даёт
AccessBusyError, прочие Win32-ошибки не маскируются под busy. Вложенный вход
не предоставляется: второй handle ждёт и получает busy. CloseHandle в finally;
Windows освобождает lock при завершении процесса, возможна задержка очистки ОС.
Ни PID, ни возраст runs не используются.

Токен удерживается всю сессию, включая idle и периоды без SQLite. Вызывающий
модуль обязан закрыть Store до выхода. Переход maintenance → session не снимает
lock. Обратного перехода нет: закрыть сессию и заново получить maintenance.
Это позволяет будущему startup-аудиту сохранить защиту до начала работы, но
сам аудит Issue #7 здесь не реализован. Ручной запуск и расписание смогут
сериализоваться только при общем SID/профиле; дубликаты заданий не устраняются.

## Freeze POC и границы

CreateFileW GENERIC_READ, FILE_SHARE_READ, OPEN_EXISTING, handles не наследуются.
Порядок: main, -journal, -wal, -shm; отсутствующие sidecars не создаются.
Любая ошибка освобождает уже открытые handles в обратном порядке.
Исходный аварийный набор не открывается SQLite. WAL/SHM проверяются как файлы,
это не разрешение восстановления WAL в будущем протоколе.

Подтверждены два порядка: writer уже открыт → freeze получает WinError 32;
freeze уже удерживается → новая SQL-запись отклоняется. Важная деталь SQLite:
connect/BEGIN IMMEDIATE сами по себе могут пройти с read-only fallback;
проверка запрета записи использует настоящий INSERT. Также запрещены новое
write-open, unlink и rename main и каждого существующего sidecar из другого
процесса. Проверяется состав каталога и все байты до/после. Активный writer
сравнивается до его собственного rollback, который может менять журнал.

**Отсутствующее имя sidecar не заблокировано:** тест создаёт такой файл при
удерживаемом main. Последовательный захват не является атомарным снимком каталога.
POC не реализует сверку Windows file identity/алиасов, защиту каталога или
постоянный evidence-capture. Зависимый P3 не должен использовать этот примитив
как готовый безопасный capture без дополнительных проверок набора/identity,
кооперативного gate и эксплуатационного исключения сторонних клиентов.
Нет защиты от произвольных внешних процессов после снятия handles, raw disk,
администратора или уже существующих mappings. Gate не доказывает их отсутствие.

## Взаимодействие и интеграция

```mermaid
sequenceDiagram
    participant A as Managed caller (будущий)
    participant G as session_gate
    participant F as freeze_files POC
    A->>G: maintenance, timeout=5
    alt gate занят
        G-->>A: AccessBusyError, без доступа к БД
    else exclusive token
        A->>F: main и существующие sidecars
        alt ошибка частичного захвата
            F-->>A: закрыть handles, OSError
        else POC
            F-->>A: читать удерживаемые handles
            A->>F: выход, закрыть handles
        end
        A->>G: resume_session (опционально, lock остаётся)
        A->>G: выход, закрыть token/handle
    end
```

Сейчас gate используют только явные вызовы нового API и тесты. CLI, open_store,
Store и прямые SQLite-клиенты **не интегрированы**; схема v1 и их поведение не
менялись. Управляемое открытие/descriptor — P2, evidence — P3, worker/recovery —
P4, активация — P5, безопасный поиск и завершение runs — отдельная Issue #7.
Никакие статусы runs не меняются этим модулем.

## Проверки и воспроизведение

Финальные результаты: **16 passed** (3.39 s), полный набор **350 passed**
(163.36 s), `pip check`: `No broken requirements found`.
Предварительный полный прогон до добавления crash-набора: 349 passed;
эти результаты не подменяют финальный прогон.

`tests/test_access.py`, синтетические временные файлы и subprocess с pipe-ready
сигналом, bounded timeout и cleanup/kill. Полный набор включает прежние CLI/SQLite
тесты. Не требуются сеть, MAX, профили браузера или реальные данные.

```powershell
& .\.venv\Scripts\python.exe -m pip install --no-deps .
& .\.venv\Scripts\python.exe -m pytest tests/test_access.py -q --basetemp .venv/p1-target-final
& .\.venv\Scripts\python.exe -m pytest -q --basetemp .venv/p1-full-final
& .\.venv\Scripts\python.exe -m pip check
```

16 целевых сценариев: 8 комбинаций owner/contender/normal-or-kill, переход и
исключение, ожидание освобождения, два варианта sidecars, частичный захват,
оба порядка SQLite writer/freeze, kill freeze и аварийный rollback-набор.
Последний создаёт незавершённый большой UPDATE в subprocess и os._exit(91),
затем сравнивает bytes main/journal через удерживаемые handles. Это проверка
неизменности, **не восстановление**, не отключение питания и не отказ диска.

Основания механики:
[LockFileEx](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-lockfileex),
[CreateFileW](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-createfilew).
Это не заменяет ещё не выполненную cross-session проверку одного SID.
