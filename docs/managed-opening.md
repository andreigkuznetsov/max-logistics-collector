Issue #7: [maintenance-доступ](run-recovery.md) использует тот же безопасный P2 opener с mode=maintenance. Публичный managed_open остаётся mode=session. Никакой автоматической правки runs при открытии нет.

> Актуальное дополнение PR #45: поддерживаются исходная схема v1 и явное
> расширение v2 с происхождением автора `reply_panel`. Автоматической миграции
> при открытии нет. Публичный `enable_reply_authors(backup_path)` сначала выполняет
> штатный проверенный backup и публичное чтение копии под тем же владельцем
> ресурсов; затем транзакционно расширяет CHECK без изменения старых строк.
> Backup manifest, READY и B5-активация сохраняют фактическую версию 1/2.
> Исторические описания проверок v1 ниже не означают запрета этой явной операции.
> Полный актуальный контракт: [Reply-обогащение](reply-author-enrichment.md).

B4 добавляет [descriptor v2](restore-activation.md): новый managed_open принимает active v1/v2, pending отвергает до preflight/SQLite. Миграции при обычном открытии нет; rebind сохраняет формат.

# P2: descriptor, bootstrap и managed opening

Дополнение B1: управляемое представление имеет backup_to(staging_path, timeout=5.0).
[Результат, ошибки, deadline и владение дополнительными соединениями](managed-backup.md).
PendingManagedClose освобождает gate только после подтверждённого закрытия source
и всех соединений backup; явный retry_close делает одну попытку на каждое открытое.
Прежнее поведение P2 при отсутствии backup сохраняется.

Реализованы явные библиотечные операции P2. Согласованные продуктовые границы
04.11.2026 из [ADR 006](decisions/006-recovery-copy.md) не меняются.
Это не evidence-capture, recovery SQLite, активация копии или реализация Issue #7.

## API и область действия

Модуль `max_logistics_collector.managed` не обращается к файлам при импорте.

| Сигнатура | Результат |
| --- | --- |
| `bootstrap_store(path, *, profile_dir=None, timeout=5.0)` | Frozen Descriptor после успешной публикации; только существующая здоровая v1 |
| `rebind_store(path, *, profile_dir=None, timeout=5.0)` | Descriptor с прежним storage_id и generation+1; только новое имя той же физической здоровой БД |
| `managed_open(storage_id, *, profile_dir=None, timeout=5.0, clock=None)` | Context manager, выдающий Store-совместимое представление только для зарегистрированного active.path; storage_id — явный канонический UUID |
| `pending_managed_closes()` | Кортеж явных владельцев незавершённого cleanup этого процесса; не список runs и не состояние в БД |
| `PendingManagedClose.retry_close()` | Одна явная ограниченная попытка окончательного закрытия на потоке-владельце; при подтверждённом закрытии освобождает pin/gate |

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
Полный main и история читаются в память. Время **не линейно**: для одного сообщения
N — число наблюдений, V — число версий; сортировка наблюдений требует O(N log N),
поиск по всем версиям для каждого no_change — до O(N × V). Эта часть проверки
имеет верхнюю оценку O(N log N + N × V); для всей БД затраты суммируются по
сообщениям и дополняются SQLite-проверками. Память растёт с размером образа и
материализованных записей. Алгоритм в исправлении ревью не оптимизировался.

## Managed opening и ресурсы

Session gate захватывается **до чтения store.json**, проверяется explicit storage_id,
active phase, canonical path и file reference. Выполняется та же проверка здорового
снимка. Freeze снимается перед открытием SQLite, identity pin остаётся открытым,
не разрешая замену/удаление физического файла обычными Windows-операциями.
Далее `open_store(active.path, create=False, clock=clock)`. Managed-владелец хранит
исходный Store и выдаёт отдельное представление-подкласс Store того же соединения
и clock; низкоуровневый Store/open_store не меняется. Представление действительно
только внутри managed-контекста. С началом выхода все его публичные операции,
включая close/повторный context enter, становятся недоступны (StorageError).
Успешный retry cleanup не возобновляет старое представление; открыть новое.

При выходе/исключении: сначала отозвать представление, затем один Store.close.
Закрытие реального CPython sqlite3.Connection проверяется встроенным getter
in_transaction: у закрытого соединения он даёт ProgrammingError. Проверка не
выполняет SQL и не сравнивает локализованный текст. Если закрытие не подтверждено,
вызывается одна дополнительная прямая sqlite3.Connection.close с повторной
проверкой. Только подтверждение закрытия разрешает освобождение identity pin,
затем gate. При ошибке открытия до получения Store освобождаются pin/gate;
низкоуровневый open_store сохраняет своё владение частичной инициализацией.

### Ошибки cleanup и явный владелец

ManagedCleanupError содержит `errors` (исходные ошибки попыток) и `pending_close`:

- Ошибка до закрытия, дополнительное закрытие успешно: pin/gate освобождены,
  старое представление отозвано, но исходная ошибка сообщается, pending_close=None.
- Ошибка после фактического закрытия: это подтверждается проверкой, дополнительная
  попытка не нужна, защита освобождается; ошибка всё равно сообщается.
- Закрытие после дополнительной попытки не подтверждено: pending_close содержит
  PendingManagedClose. Он явно владеет исходным Store/соединением, pin и gate;
  то же владение сильно удерживает реестр процесса. Освобождения через GC или
  __del__ нет. Старое представление не позволяет пользоваться живым соединением.
- При одновременной ошибке тела и cleanup выбрасывается BaseExceptionGroup
  (для обычных Exception — ExceptionGroup), с исходной ошибкой тела первым
  элементом и cleanup-ошибкой вторым. Ни ошибка тела, ни ошибки close не теряются.
  При успешном cleanup ошибка тела передаётся без такой дополнительной группы.

Продолжение после неподтверждённого закрытия: получить владельца из ошибки
`pending_close` (либо `pending_managed_closes()`, если исключение уже не сохранено),
на том же потоке вызвать `retry_close()`. У владельца есть неизменяемый `id` и
свойство `released`. Каждый вызов делает **не более одной** прямой попытки, не
повторяет Store.close и не запускает бесконечный цикл. При новом отказе тот же
владелец/защита сохраняются и сообщается ManagedCleanupError; при успехе pin/gate
закрываются, владелец удаляется из реестра. Повтор после released — бездействие.
Другой поток не вправе выполнять cleanup; передача Store/токена между потоками
не поддерживается. Пока закрытие невозможно, работу в этом профиле не продолжать:
конкуренты получают busy. Явное завершение процесса остаётся способом прекратить
его владение ОС; не удалять access.lock и не обходить защиту другим профилем.

Ошибки cleanup не отменяют уже выполненные COMMIT и не выдают их за откат.
Никакого автоматического running → interrupted, аудита Issue #7, capture или recovery.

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
        C->>S: revoke view, Store.close, confirm closed
        opt closure unconfirmed
            C->>S: one direct final close, confirm again
        end
        alt still unconfirmed
            C-->>C: error + retained owner (pin/gate stay held)
            C->>S: explicit bounded retry_close, confirm closed
        else confirmed
            C-->>C: propagate cleanup error if any
        end
    end
    Note over C,G: Release only after SQLite closure confirmed (or never opened)
    C->>V: close handles
    C->>G: release last
```

## Ошибки и проверки

Новые результаты после исправлений ревью: **64 целевых passed** (54.71 s),
**414 полного набора passed** (210.86 s), `pip check` — `No broken requirements found`.
Команды через `.venv\Scripts\python.exe -m`: pytest tests/test_managed.py с
`--basetemp .venv/p2-cleanup-target-final`, полный pytest с
`--basetemp .venv/p2-cleanup-full-final`, затем pip check. Узкий предварительный
cleanup-прогон: 9 passed (11.44 s). Проверены diff и 140 локальных ссылок/якорей.
Целевое ревью подтвердило изоляцию изменений от низкоуровневого Store/open_store,
DDL и алгоритма истории. Естественный отказ SQLite.close не воспроизводился;
отказы close в регрессиях — инъекции на реальном соединении.

Прежние результаты до исправлений, не новый прогон: Windows 10 x64 10.0.19045, CPython 3.14.10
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
ManagedCleanupError/группа ошибок: правила явного владения описаны выше.

`tests/test_managed.py`: временные файловые БД/профили, цепочка updated/no_change,
roundtrip и записи через managed API, существующая/повреждённая регистрация,
ошибки пути/identity/rebind/sidecars/публикации, порча истории при валидных FK,
сохранность байтов, закрытие Store до gate, освобождение при ошибке открытия,
конкурирующие процессы в bootstrap/managed_open и kill до/после публикации JSON.
Барьер сообщает готовность после захвата gate/перед публикацией, parent выполняет
реальные конкурирующие вызовы и проверяет busy, дети завершаются в finally.
Crash-пробы — process termination, не power loss/физический отказ диска.
Регрессии cleanup используют **реальное** SQLite-соединение, но узкие исключения
Store.close/дополнительного close **инъецируются**; это не воспроизведение
естественного отказа SQLite или диска. Проверяются публичная недоступность всех
операций старого Store, независимая SQL-проверка фактического соединения, реальный
LockFileEx конкурента в subprocess (ответ только после операции), pin до явного
освобождения, ограниченные повторы и последующее managed opening. Родитель удерживает
исследуемое состояние до завершения subprocess; тайм-аут и kill/cleanup обязательны.

```powershell
& .\.venv\Scripts\python.exe -m pip install --no-deps .
& .\.venv\Scripts\python.exe -m pytest tests/test_managed.py -q --basetemp .venv/p2-cleanup-target-final
& .\.venv\Scripts\python.exe -m pytest -q --basetemp .venv/p2-cleanup-full-final
& .\.venv\Scripts\python.exe -m pip check
```

Windows Server 2019/2022, cross-session/RDP/планировщик, namespace races со сторонними
клиентами, disk-full/ACL-сценарии и отключение питания не объявляются проверенными.
Следующий атомарный этап P3: evidence-capture, с обязательным конкурентным критерием
[P1](session-gate.md#freeze-poc-и-границы); не начинается в этом задании.

Технические основания: [Windows file information](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-getfileinformationbyhandle),
[Python rename/replace/fsync](https://docs.python.org/3.14/library/os.html#os.rename).
