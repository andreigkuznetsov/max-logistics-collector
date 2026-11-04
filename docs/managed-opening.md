# P2: descriptor, bootstrap и managed opening

Реализованы явные библиотечные операции P2. Согласованные продуктовые границы
04.11.2026 из [ADR 006](decisions/006-recovery-copy.md) не меняются.
Это не evidence-capture, recovery SQLite, активация копии или реализация Issue #7.

## API и область действия

Модуль `max_logistics_collector.managed` не обращается к файлам при импорте.

| Сигнатура | Результат |
| --- | --- |
| `bootstrap_store(path, *, profile_dir=None, timeout=5.0)` | Frozen Descriptor после успешной публикации; только существующая здоровая v1 |
| `rebind_store(path, *, profile_dir=None, timeout=5.0)` | Descriptor с прежним storage_id и generation+1; только новое имя той же физической здоровой БД |
| `managed_open(storage_id, *, profile_dir=None, timeout=5.0, clock=None)` | Context manager, выдающий обычный Store только для зарегистрированного active.path; storage_id — явный канонический UUID |

`Descriptor(format, storage_id, generation, phase, profile, active, switch)` и
`FileReference(path, volume_serial, file_id)` — frozen dataclass, без handles или
SQLite-соединений. Bootstrap явно возвращает storage_id; вызывающий модуль должен
сохранить результат/явно выбрать профиль, а не выбирать случайную копию БД.
Managed opening не принимает альтернативный путь к БД. Неизвестный/старый storage_id
отвергается до открытия БД; UUID после утраты регистрации не восстанавливается угадыванием.

Default: `%LOCALAPPDATA%\max-logistics-collector`, общий gate `access.lock` и
дескриптор `store.json`. `profile_dir` — seam временных тестов/встраивания.
Общий путь обеспечивает координацию; разные профили даже одного SID не разделяют
gate. Для прототипа один managed-профиль/активная БД на SID; разные SID с одной
БД не поддерживаются. Токены не используются совместно несколькими потоками.

Новые операции требуют **локального фиксированного NTFS-тома** для профиля и БД.
Сетевые/съёмные диски, другие ФС, hard links и alternate data streams отвергаются.
Не размещать БД/профиль в синхронизируемом каталоге. Редиректоры, нестандартные
mount/reparse-сценарии и cross-session не объявлены проверенными.
Канонизация пути — `Path.resolve(strict=True)` для существующей БД.

## Дескриптор и публикация

Формат [recovery-control §2](recovery-control.md#2-формат-и-смысл-регистрации)
сохранён: format=1, UUID storage_id, положительный INTEGER generation, phase=active,
profile=`sqlite-v1-single-main-delete`, active={path,volume_serial,file_id}, switch=null.
NTFS reference берётся через GetFileInformationByHandle с удерживаемого handle:
volume_serial — 8 hex цифр, file_id — 16 hex цифр FileIndexHigh/Low. UUID обозначает
логическую историю, reference — физический файл, path — адрес. Ни hash живой БД,
ни PID, ни статус run в регистрации не добавлены. Identity не доказывает отсутствия
посторонних изменений и не является вечным криптографическим идентификатором.

Проверяются точные ключи/типы, UUID, абсолютный путь, hex reference; bool не
принимается за INTEGER. Duplicate JSON keys, не-UTF8, повреждение/лишние ключи,
неизвестный format/profile и любой switch_pending/не-null switch дают отказ.
Pending не исправляется и не отменяется автоматически. Максимум JSON — 64 KiB.

Под maintenance gate: уникальный `.store-<UUID>.tmp` рядом с store.json через `xb`,
сериализация UTF-8, проверка формата, flush/fsync/close. Первая публикация —
Windows `os.rename`, **без перезаписи** существующего имени. Для rebind —
повторное сравнение ожидаемого дескриптора и одна `os.replace` в том же каталоге.
После ошибки собственный неопубликованный tmp удаляется, исходная БД не меняется.
После завершения процесса orphan tmp может остаться; он никогда не выбирается
вместо отсутствующего/повреждённого store.json. Файлы пользователя не очищаются.
Атомарность процесса не означает устойчивость метаданных при отключении питания.

## Bootstrap и потеря регистрации

1. Захват maintenance gate до обращения к регистрации и БД. Существующий store.json,
   даже ошибочный, не заменяется повторным bootstrap.
2. Существующий локальный файл: удержать read handle с FILE_SHARE_READ|WRITE без
   DELETE (identity pin), определить NTFS reference. Проверить отсутствие sidecars.
3. Freeze main/существующих sidecars по P1, сопоставить identity pin/frozen handle,
   отказать на любом -journal/-wal/-shm. Прочитать main **с удерживаемого handle**.
4. Принять только rollback header 1/1. Deserialize в приватную память; проверить
   точную схему/user_version v1, integrity_check, foreign_key_check и прикладную
   историю. Пустая/чужая/более новая БД не регистрируется.
5. Опубликовать Descriptor с новым UUID и generation=1. Ни один SQLite-вызов не
   открывает исходную БД при bootstrap/rebind. Handles и gate освобождаются при
   любом отказе. IDs, содержимое и статусы runs не меняются.

Повтор bootstrap — RegistrationError, включая повтор на тот же путь.
При потере регистрации managed_open останавливается. Только **явный** bootstrap
здорового выбранного файла может создать новый UUID, без присоединения старых
recovery-материалов. Аварийный набор даже без регистрации сохраняется и отклоняется.
При переименовании managed_open отказывает на старом пути; явный rebind допускает
только тот же volume/file ID. Копия на другой файл/том не rebind и не активация.

## История: необходимая зависимость bootstrap

Контракт bootstrap уже требует проверки прикладной истории. Поэтому P2 добавляет
общий внутренний `storage.health.validate_history` для приватного снимка; P4 сможет
использовать его позже, но recovery-worker и публикация кандидата здесь отсутствуют.
Это уточнение расположения общего кода, не перенос recovery в P2 и не новая политика.

Проверяются непрерывность revision, inserted/updated/no_change, creator и recorded_at,
историческая effective_revision в порядке observations.id отдельно для сообщения,
отсутствие версии у no_change, различие принятого состояния у updated, неубывание
observed_at, first_seen/last_seen/last_present, валидные payload/временные группы и
сохранённые модели runs. Равные времена, разные runs, backward recorded_at clocks,
конфликтный payload, неизвестное время и прежнее известное время нового edit-event
допустимы. Не replay merge и не доказательство полноты всей утраченной истории.
См. [таблицу инвариантов](recovery-history-checks.md).
Полный main и история читаются в память; объём/время линейны по данным, часть
проверок creator/no_change выполняет поиск по версиям; оптимизация не заявляется.

## Managed opening и ресурсы

Session gate захватывается **до чтения store.json**, проверяется explicit storage_id,
active phase, canonical path и file reference. Выполняется та же проверка здорового
снимка. Freeze снимается перед открытием SQLite, identity pin остаётся открытым,
не разрешая замену/удаление физического файла обычными Windows-операциями.
Далее `open_store(active.path, create=False, clock=clock)`, yield Store.
При выходе, исключении или ошибке открытия: сначала закрыть SQLite, затем pin,
последним gate. Никакого автоматического running → interrupted и аудита Issue #7.

**Граница гарантий:** freeze POC не резервирует отсутствующие sidecar names.
Bootstrap/managed opening требуют закрытых сторонних клиентов и отсутствия внешнего
писателя/синхронизатора на всё время операции. Общий gate обеспечивает это только
для участников протокола. Повторные sidecar checks — защитные отказы, не доказательство
атомарности namespace и не замена обязательного конкурентного критерия P3.
На handoff freeze → SQLite произвольный внешний writer не исключается этим API;
проверить отсутствие любого такого процесса автоматически P2 не умеет. При нарушении
эксплуатационного предусловия гарантии здорового открытия не заявляются. Контракт P1
не обходится: P2 не публикует evidence/CAPTURED и не заявляет recovery-снимок.
Если требуется работа при неконтролируемом внешнем доступе, сначала нужен отдельный
доказанный механизм защиты namespace/handoff; это не реализовано в этом PR.

Новые entrypoints используют gate. Старый `storage.open_store(path, create=...)`
и Store сохранены и не стали managed автоматически; их сторонние пользователи
обязаны закрыться перед maintenance. CLI остаётся информационным, новых команд
bootstrap/recovery не добавлено; --help/--version не создают профиль/БД.

```mermaid
sequenceDiagram
    participant C as Caller
    participant G as Profile gate
    participant D as store.json
    participant V as Memory validator + file pin
    participant S as SQLite Store
    C->>G: maintenance bootstrap / session managed_open
    C->>D: reject existing / read and validate active + UUID
    C->>V: identity pin, freeze, no-sidecars, validate private memory
    alt bootstrap
        C->>D: fsync tmp + no-overwrite rename
    else managed_open
        V-->>C: unfreeze, retain identity pin
        C->>S: open_store(create=False)
        C->>S: public operations
        C->>S: close, including on error
    end
    C->>V: close handles
    C->>G: release last
```

## Ошибки и проверки

Фактически проверено 04.11.2026: Windows 10 x64 10.0.19045, CPython 3.14.10
AMD64, SQLite 3.50.4, локальный NTFS. Обычная установка wheel в проектную .venv
успешна. Финальный целевой прогон с basetemp `.venv/p2-target-final-2`:
**57 passed** (46.76 s); полный `.venv/p2-full-final`: **407 passed** (202.76 s).
`pip check`: `No broken requirements found`. Проверены diff и 139 локальных
ссылок/целевых якорей Markdown. Предварительные прогоны 42/53 тестов не являются
финальным результатом. При ревью уточнены явный storage_id, определение тома
фактического пути и проверки ошибок; принятые продуктовые правила не менялись.

RegistrationError: невалидный/отсутствующий/неподдерживаемый descriptor, неверный
storage_id/identity, повтор bootstrap, sidecars, невалидный SQLite image.
StorageError и подклассы: несовместимая схема/история или отказ существующего
open_store. AccessBusyError: gate занят до timeout. OSError/FileNotFoundError:
путь, права, native freeze/sharing и публикация. Ошибки не содержат тексты сообщений.
Потерянный ответ публикации не равен откату: следующий вызов проверяет store.json;
повтор bootstrap не переписывает успешную регистрацию.

`tests/test_managed.py`: временные файловые БД/профили, цепочка updated/no_change,
roundtrip и записи через managed API, существующая/повреждённая регистрация,
ошибки пути/identity/rebind/sidecars/публикации, порча истории при валидных FK,
сохранность байтов, закрытие Store до gate, освобождение при ошибке открытия,
конкурирующие процессы в bootstrap/managed_open и kill до/после публикации JSON.
Барьер сообщает готовность после захвата gate/перед публикацией, parent выполняет
реальные конкурирующие вызовы и проверяет busy, дети завершаются в finally.
Crash-пробы — process termination, не power loss/физический отказ диска.

```powershell
& .\.venv\Scripts\python.exe -m pip install --no-deps .
& .\.venv\Scripts\python.exe -m pytest tests/test_managed.py -q --basetemp .venv/p2-target-final
& .\.venv\Scripts\python.exe -m pytest -q --basetemp .venv/p2-full-final
& .\.venv\Scripts\python.exe -m pip check
```

Windows Server 2019/2022, cross-session/RDP/планировщик, namespace races со сторонними
клиентами, disk-full/ACL-сценарии и отключение питания не объявляются проверенными.
Следующий атомарный этап P3: evidence-capture, с обязательным конкурентным критерием
[P1](session-gate.md#freeze-poc-и-границы); не начинается в этом задании.

Технические основания: [Windows file information](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-getfileinformationbyhandle),
[Python rename/replace/fsync](https://docs.python.org/3.14/library/os.html#os.rename).
