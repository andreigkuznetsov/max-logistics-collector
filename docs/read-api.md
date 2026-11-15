# Публичные методы чтения хранилища

Реализованы get_message, list_versions, list_run_observations и модели результатов
в storage/records.py. Контракт расширяет чтение, не изменяет observe, схему v1,
CLI или согласованные правила объединения. Ни отчётности, ни новых зависимостей нет.

## Сигнатуры, порядок и объём

| Метод | Результат | Неизвестный идентификатор | Порядок и объём |
| --- | --- | --- | --- |
| get_message(key: MessageKey) | MessageRecord или None | None | Одно сообщение по полному ключу и его максимальная revision |
| list_versions(key: MessageKey) | list[MessageVersionRecord] | [] | Все версии по revision ASC |
| list_run_observations(run_id: int) | list[ObservationRecord] | RunNotFoundError | Все наблюдения только этого запуска по observations.id ASC; существующий пустой запуск → [] |

Полный MessageKey — source_system/identity_namespace/chat_id/source_message_id.
В v1 допускаются только max/max_link, остальные значения отклоняются входной моделью.
Все части ID регистрозависимы, не обрезаются и не нормализуются. Неправильная модель
ключа или неверный тип/диапазон run_id (включая bool) → ValidationError до транзакции.
SQLite BUSY/LOCKED → StorageBusyError, прочие SQL-ошибки → StorageError.
Некорректное сохранённое время/JSON или отсутствие версии у существующего сообщения
вызывают StorageError без исправления данных. Прямые внешние SQL-изменения не поддерживаются.

Отсутствующие детали прежнего проекта выбраны минимально: для неизвестного
сообщения list_versions возвращает [], неизвестный запуск отличается от пустого,
наблюдение не дублирует историческую версию целиком. Пагинации и скрытого LIMIT
у списков нет. Весь результат материализуется в памяти; объём и время чтения растут
с историей. В get_message выбирается только одна текущая версия, что не ограничивает списки.
Порядок не зависит от observed_at/recorded_at; равные временные метки допустимы.

## Модели данных и связи

Все три модели — frozen dataclass, не курсоры/соединения. Возвращённые модели
доступны после закрытия Store. Список можно изменять локально; на БД это не влияет.

- MessageRecord: все восемь столбцов messages (id, source_system,
  identity_namespace, chat_id, source_message_id, first_seen_at, last_seen_at,
  last_present_at) и current_version: MessageVersionRecord.
- MessageVersionRecord: все столбцы message_versions с исходными именами,
  включая message_id/revision, created_by_observation_id, recorded_at, текст,
  автора и origin, временные группы, availability и свидетельства редактирования.
- ObservationRecord: все скалярные столбцы observations с исходными именами;
  дополнительно source_message_id из messages, чтобы восстановить полный MessageKey
  и прочитать связанную историю без прямого SQL;
  вместо payload_json — payload: dict с декодированным JSON, вместо conflicts_json —
  conflicts: tuple[str, ...]. Каждое чтение декодирует новый независимый payload,
  включая вложенные dict/list. Изменение этого дерева не изменяет БД или следующее чтение.

Служебные first/last_seen, last_present, observed_at, recorded_at и метки обнаружения
возвращаются как aware datetime UTC либо None для NULL. Они читаются из БД,
а не вычисляются заново. Значения message_time и source_edited_at остаются
строками value/raw/precision/zone либо None: дата не становится полуночью,
минута не получает секунд, неизвестный пояс не становится UTC.
NULL текста отличается от '', Unicode/пробелы/NUL и origin сохраняются точно.

source_edited_at — последнее известное время, не обязательно время события
source_edit_event_key текущего снимка. Исходный edited_time конкретного события
находится в payload его наблюдения; неизвестное время не заменяется прежним.

MessageRecord.current_version — актуальный снимок на момент этого вызова.
Историческая версия определяется парой (message_id, revision), наблюдение —
observations.id. ObservationRecord.effective_revision сохраняет именно результат
данного наблюдения: при no_change это прежняя версия, при updated — созданная.
Чтение наблюдений не делает JOIN с текущей версией и не подменяет эту ссылку.
Историю сообщения можно получить list_versions по полному ключу из ObservationRecord,
сопоставив message_id/revision;
created_by_observation_id версии указывает на наблюдение, создавшее её.

## Согласованность и взаимодействие

Каждый из трёх методов использует отдельный BEGIN (deferred) → SELECT → COMMIT.
SQLite фиксирует снимок при первом чтении; все SELECT одного вызова читают его.
get_message собирает метаданные и текущую версию двумя запросами; list_run_observations
сначала проверяет существование запуска, затем читает наблюдения в той же транзакции.
Успешный результат выходит только после COMMIT; ошибка откатывает транзакцию.
Часы не вызываются, записей, статусов, seen и истории чтение не меняет.

```mermaid
sequenceDiagram
    participant C as Вызывающий модуль
    participant S as Store
    participant D as SQLite
    C->>S: get_message / list_versions / list_run_observations
    S->>S: Валидация идентификатора
    S->>D: BEGIN deferred
    S->>D: SELECT метаданных/существования и записей одного снимка
    D-->>S: Строки по revision или observations.id
    S->>S: records.py: frozen-модели, новый payload, UTC служебных меток
    alt Успех
        S->>D: COMMIT без записей
        S-->>C: Модели / None / полный список
    else Ошибка
        S->>D: ROLLBACK
        S-->>C: Ошибка без изменения данных
    end
```

Гарантия относится к одному вызову, не к нескольким вызовам вместе. Между ними
другой писатель может добавить новую версию; get_message не обещает оставаться
актуальным после возврата. Исторические версии и ссылки наблюдений API не переписывает.
В DELETE-режиме длительное чтение может задерживать COMMIT другого писателя;
BEGIN IMMEDIATE для чтения не используется. Store рассчитан на последовательные
вызовы одного соединения, не на вложенные транзакции или одновременное использование
соединения разными потоками. Гарантии open_store/preflight не изменены.

## Проверки и ограничения

Тесты test_storage_reads.py используют только синтетические данные и временные
файловые БД: первое чтение, цепочка updated/no_change/updated, исторические связи,
разделение ключей/запусков, пустые результаты, порядок при одинаковых метках,
NULL/пустой/Unicode и точность времени, reopen, полные списки свыше 100 записей,
изменение вложенного payload, неизменность строк/файла/статусов и отсутствие вызовов
часов. Между SELECT get_message конкурентный писатель получает StorageBusyError;
после чтения он успешно записывает данные, подтверждая границу снимка в DELETE-режиме.
Результаты: [testing.md](testing.md#этап-публичного-чтения).

Recovery журналов SQLite и Issue #7 остаются незавершёнными и обязательными до
реального сбора. MAX, Playwright, расписание, GUI, классификация и отчёты не добавлены.
Линейный поиск событий не оптимизирован. Windows Server 2019/2022, реальный MAX,
аварийное завершение процесса и физические ошибки диска не проверены этим этапом.

## Согласованный снимок офлайн-проекции

Store.saved_flight_snapshot() возвращает FlightSnapshot: messages (tuple), terminal_codes
(frozenset), decisions и directory (новые detached dict). Все части прочитаны внутри
одной read-транзакции, без миграции/записи. Доступны после закрытия Store; локальное
изменение dict не изменяет БД. Назначение — общий UI/Excel расчёт всего сохранённого
набора, не фильтр по периоду. Порядок сообщений — messages.id ASC, версия — максимальная
revision. Ошибки чтения и отсутствующая версия не скрываются. Подробнее —
[контракт офлайн-выгрузки](offline-excel.md).

## Редактор существующего справочника

Новые команды manage_directory и расширенный change_terminal_membership, снимки archived/base_country_ref и совместимость формата событий описаны в [контракте редактора](directory-editor.md). Архив не исключает код из known_terminal_codes и исторических отчётов.

## Расширенное ручное исключение из статистики (#115)

Store.exclude_flight и undo_flight_exclusion используют прежние сигнатуры,
source_revision/expected_decision/operation_key и один flight_decisions/state.
Исключение допускает принятые и уточняемые сообщения с собственным кандидатом,
включая принятые после correct_flight. Причина обязательна, до255символов;
подтверждение неправильности номера не требуется. В before сохраняется точное
предыдущее решение. Undo возвращает его и применяет текущие правила проекции,
без принудительного выбора прежней вкладки. Прежние kind/payload/reasons/IDs
не меняются, новой DB-схемы/миграции нет. Подробный [контракт](manual-exclusions.md).

## Обновление сообщений117

Store.start_run и CollectionSession.start_run принимают optional keyword
context_reason: строка контекста записывается в coverage_reason атомарно с
running/unknown. Без keyword прежнее поведение не меняется. Новое поле
FlightSnapshot.collection_runs - detached tuple RunRecord из той же транзакции,
что messages/decisions/directory, с default=(). Прежние четырёхпозиционные
конструкторы сохраняются. OfflineSnapshot тоже передаёт collection_runs.
Операция execute, typed partial, backup и [ограничения источника](message-refresh.md)
описаны отдельно; Qt/Excel не создают второй механизм сбора.

FlightSnapshot/OfflineSnapshot дополнены optional collection_backup. Его чтение
через CorrectionSession.saved_snapshot/read_saved использует B5 backup_status с
read_only=True под той же owning managed сессией. Каталоги/initial receipt не
создаются; known unbacked_run_ids не выдаются за last successful update.
BackupState дополнен unbacked_run_ids с default=(); прежний run_id по-прежнему
указывает максимальный непокрытый succeeded run. Низкоуровневый SQL snapshot
сохраняет default collection_backup=None; он сам не доказывает публикацию backup.
