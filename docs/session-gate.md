Issue #7 реализует [startup-аудит и handoff](run-recovery.md) на существующем SessionToken. Гарантии ниже относятся только к одному общему профилю и сотрудничающим исполнителям.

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
Координацию обеспечивает общий путь профиля и тот же lock-file, а не SID сам по
себе: разные профили не разделяют gate даже у одного Windows-пользователя.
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
lock. Один токен принадлежит одному последовательному потоку управления;
совместное использование токена несколькими потоками не поддерживается.
Независимые захваты из разных потоков конкурируют через тот же OS lock.
Обратного перехода нет: закрыть сессию и заново получить maintenance.
Это позволяет startup-аудиту run_recovery сохранить защиту до начала работы.
Сам модуль access не выполняет аудит и не меняет runs. Ручной запуск и расписание смогут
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
**Обязательный критерий допуска P3 к реальному использованию:** конкурентное
создание или изменение sidecar не должно приводить к публикации несогласованного
набора как успешно захваченного. Одной повторной проверки наличия файлов
недостаточно; механизм capture в P1 не реализуется.

Проверяемый сценарий P3: отдельный процесс по barriers создаёт ранее отсутствующий
journal/WAL/SHM либо меняет существующий sidecar между определением набора,
чтением файлов и публикацией результата. Проверить также изменение после
последней проверки наличия перед публикацией. Каждый порядок синхронизируется
явно, без надежды на задержки запуска. Допустим только согласованный набор
(его принадлежность одному состоянию проверяет синтетический oracle сценария)
либо явный отказ без CAPTURED/другого признака успеха. Если механизм не может
обеспечить этот исход в заявленных условиях, capture к использованию не допускается.
Это будущая обязательная проверка, не результат текущего POC и не обещание защиты
от всех произвольных сторонних процессов.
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

Gate используют явные вызовы access API, тесты и
[P2 bootstrap/rebind/managed_open](managed-opening.md). CLI, open_store,
Store и прямые SQLite-клиенты **не интегрированы**; схема v1 и их поведение не
менялись. Управляемое открытие/descriptor P2 реализовано отдельно, evidence — P3, worker/recovery —
P4, активация — P5, безопасный поиск и завершение runs — отдельная Issue #7.
Никакие статусы runs не меняются этим модулем.

## Проверки и воспроизведение

После исправлений ревью PR #12 заново выполнены:
`pytest tests/test_access.py -q --basetemp .venv/p1-p2-target` — **16 passed**
(3.94 s), `pytest -q --basetemp .venv/p1-p2-full` — **350 passed** (156.78 s),
`pip check` — `No broken requirements found`. Все команды выполнялись через
`.venv\Scripts\python.exe -m`; среда та же Windows 10/Python/SQLite, указанная выше.
Проверены diff и 124 локальные ссылки/целевые якоря Markdown.

Ранее полученные результаты: **16 passed** (3.39 s), полный набор **350 passed**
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

После ревью тест успешного ожидания больше не использует таймер: владелец
удерживает gate, дочерний конкурент вызывает настоящий LockFileEx. Только после
его отказа ERROR_LOCK_VIOLATION=33 тестовая обёртка отправляет `contended`.
Родитель разрешает владельцу выйти, а конкурент получает тот же gate в пределах
5-секундного timeout и отправляет `ready`. Обёртка только наблюдает результат
Win32, сохраняет GetLastError и не заменяет блокировку имитацией. Публичного
тестового API нет; subprocess завершаются и при ошибках.
Отрицательные файловые проверки требуют WinError 32 (включая write-open через
CreateFileW вместо теряющего WinError CRT). После снятия freeze те же операции
write-open/rename/unlink проходят с восстановлением синтетических файлов.
SQL INSERT под freeze требует SQLITE_READONLY, после освобождения тот же INSERT
допустим и откатывается. Локализованные тексты ошибок не сравниваются.

Основания механики:
[LockFileEx](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-lockfileex),
[CreateFileW](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-createfilew).
Это не заменяет ещё не выполненную cross-session проверку одного SID.
