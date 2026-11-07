run_recovery: [явный поиск/interrupt и handoff к B5](run-recovery.md) под одним maintenance gate. managed_open сохраняет session API; общий private helper P2 удерживает token до подтверждённого close.

> Актуальное дополнение PR #45: поддерживаются исходная схема v1 и явное
> расширение v2 с происхождением автора `reply_panel`. Автоматической миграции
> при открытии нет. Публичный `enable_reply_authors(backup_path)` сначала выполняет
> штатный проверенный backup и публичное чтение копии под тем же владельцем
> ресурсов; затем транзакционно расширяет CHECK без изменения старых строк.
> Backup manifest, READY и B5-активация сохраняют фактическую версию 1/2.
> Исторические описания проверок v1 ниже не означают запрета этой явной операции.
> Полный актуальный контракт: [Reply-обогащение](reply-author-enrichment.md).

B5: [collection_workflow](collection-workflow.md) координирует initial/finish/backup/retry и план покрытия под одним managed gate. Низкоуровневые API и CLI не получают эту политику автоматически.

B4: descriptor_control строго читает format 1/2; restore_activation реализует start/complete/cancel/status под общим gate, без SQLite source. [API и формат](restore-activation.md).

Модуль restore_candidate реализует отдельный maintenance API B3 без открытия active source через SQLite. Registered READY связывает expected descriptor и новую physical identity; IMPORT_READY — явный новый logical import без догадок регистрации. [API и протокол B3/B4](restore-candidate.md).

Модуль backup_catalog реализует B2 через managed Store.publish_backup/backup_catalog под тем же gate. private_files создаёт и проверяет SID+SYSTEM DACL. Форматы, модели, ошибки и взаимодействия — [контракт B2](backup-catalog.md). B1 и низкоуровневый API сохраняются.

# Контракты модулей

`experiment` — отдельный E1 entrypoint/двухпроходный оркестратор, только публичные
методы Store и P1/P2. `max_browser` — лениво подключаемый Chromium DOM-адаптер,
свежая ссылка/даты/неизвестные поля; [API потока и ограничения](e1-runtime.md).
Это не интеграция существующего информационного CLI и не регулярный сборщик.

Модуль backup реализует B1: только _ManagedStore.backup_to под уже удерживаемым gate,
[проверка новой standalone-копии и immutable VerifiedBackup](managed-backup.md).
Низкоуровневый Store, схема v1 и CLI не меняются. Ротация/recovery/активация не входят.

Публичные операции managed-владельца для B1–B5 описаны в
[согласованном проекте](backup-restore.md) и связанных контрактах:
backup здорового соединения → проверенный каталог двух копий → подготовка
кандидата → descriptor activation. Они не открывают аварийный source и не
меняют running. Текущий Store/API и SQLite-схема v1 не изменены этим решением.

Отдельный модуль `max_logistics_collector.access`: явные session_gate и
экспериментальный freeze_files; [сигнатуры, ошибки и интеграция](session-gate.md).
Store/open_store и CLI не захватывают gate автоматически.
`max_logistics_collector.managed` реализует bootstrap_store/rebind_store и
managed_open с явным storage_id; [модели, ошибки и ресурсный контракт P2](managed-opening.md).
При выходе managed-представление отзывается. Неподтверждённое закрытие сохраняет
pin/gate у явного PendingManagedClose до retry_close; ошибки тела и cleanup
сохраняются в группе. Низкоуровневый Store не меняется.
`storage.health` проверяет прикладную историю приватного снимка для bootstrap.

Модели и методы — технический проект. Правила конфликтов имени и объединения
времени **согласованы пользователем 2026-11-03**. Реализованы open_store, Store.close,
context manager и start_run/get_run/finish_run/mark_interrupted с моделями запусков.
Также реализованы модели наблюдения и observe: первое наблюдение, объединение
существующего сообщения и точный retry. [Точный объём и последовательность](merge-observations.md).
Также реализованы get_message/list_versions/list_run_observations и
[модели чтения](read-api.md); все методы таблицы ниже реализованы.
SQL-ограничения и алгоритмы объединения проверяются отдельно на синтетических данных.
Базовые утверждённые требования перечислены в [решении 001](decisions/001-storage-scope.md).

## Входные модели

`MessageKey(source_system, identity_namespace, chat_id, source_message_id)`:
непустые строки, source_system=max, identity_namespace=max_link. ID case-sensitive.

`RunScope(source_system, identity_namespace, chat_id)` и
`RequestedPeriod(requested_from, requested_to)` — один чат, один период [from,to).
Период целиком отсутствует либо обе границы aware и from < to.
RunScope и RequestedPeriod реализованы как frozen dataclass. Границы RequestedPeriod
принимают aware datetime либо корректную ISO 8601 строку с поясом; проверяются
календарь/время и сравнение моментов после нормализации в UTC. Регистр/строки chat_id
не нормализуются; пустой ID и нулевой байт запрещены. Вход adapter — browser/bot,
как строка или Adapter. RunStatus/CoverageStatus — StrEnum, API также принимает их строки.
Входные модели наблюдений и модели чтения снимков реализованы.

`TextReading(state, value)`:
- `absent`: value отсутствует;
- `partial`: value — исходная частично прочитанная строка;
- `complete`: value — исходная полная строка, включая `''`.
`complete` — явное подтверждение адаптером полного чтения именно этого сообщения.

`AuthorReading(name, origin)` необязателен. Если задан — непустое имя и один из
`message_header|profile|group_continuation`. Стабильного ID автора нет. Пустое имя
не означает удаление известного автора; адаптер передаёт отсутствие AuthorReading.

`MessageTimeReading(raw, value, precision, zone, same_context_confirmed=False)` необязателен:
- raw — непустая строка исходного отображения;
- unknown: value и zone отсутствуют;
- date: value `YYYY-MM-DD`;
- minute: value `YYYY-MM-DDTHH:MM`;
- second: value `YYYY-MM-DDTHH:MM:SS`;
- zone — подтверждённый offset либо отсутствует; при date предлагается только NULL.
- same_context_confirmed — bool, по умолчанию false; свидетельство адаптера об
  общей шкале локального времени при сравнении с прежним чтением. Не выводить из observed_at.
Дата/время проверяются календарно, не только регулярным выражением. При date без
zone вся временная группа трактуется как локальная дата, а не полночь UTC.
Относительные даты и часовой пояс определяет адаптер по контексту observed_at;
неразрешённое «вчера» сохраняется raw с precision=unknown.

`MessageObservation(key, observed_at, text, author, message_time, availability, source_edit)`.
observed_at — aware datetime; text — обязательная модель даже для absent;
author/message_time отсутствуют целиком или валидны. Неизвестные поля отклоняются.

`AvailabilityReading(state, reason_code=None, evidence=None)`:
state=present/unavailable/deleted_confirmed/not_in_selection. Правила допустимости
полей и переходов заданы в [модели доступности](database.md#изменения-содержимого-и-доступность).
Источник должен явно подтвердить удаление; ошибка ссылки/сети таким подтверждением не является.
`SourceEditEvidence(event_key, raw, edited_time=None)` — необязательный блок;
передаётся только при достоверном сигнале редактирования источника. event_key —
строка либо NULL, когда источник не предоставляет устойчивую идентичность события;
NULL не заменяется локальным ключом. edited_time — MessageTimeReading.
Для нового события edited_time=None либо precision=unknown не стирает последнюю
известную группу source_edited_at. Она не приписывается новому событию: его исходное
edited_time сохраняется в payload. Известное время нового события принимается целиком.
Достаточность сигнала и режим без ключа определены в
[контракте свидетельств](database.md#изменения-содержимого-и-доступность). Это не вывод из changed text.
Повтор старого event_key не считается новым редактированием; противоречащее
свидетельство сохраняется как конфликт. Без event_key блок сохраняется только в
наблюдении с source_edit_unkeyed, без обновления идентифицированного события снимка.
Конкретные поля — технический проект; согласованные продуктовые правила перечислены в ADR 005.

payload_json содержит `contract_version=1`, `text` (state/value), `author`
(name/origin либо null), `message_time` (raw/value/precision/zone/same_context_confirmed либо null),
`availability` (state/reason_code/evidence), `source_edit` (event_key/raw/edited_time либо null).
Отсутствующий optional-блок канонизируется в null; отсутствующий text.value — в null.
Ключ сообщения и observed_at хранятся в отдельных столбцах и тоже участвуют
в проверке повтора. Не включаются произвольные метаданные, ссылки, HTML и секреты.
Сравнение JSON семантическое по этому каноническому представлению, строки точные.
Все новые входные поля входят в сравнение повтора; диагностики, recorded_at,
результат и версия — нет. contract_version остаётся 1: реализация ещё не выпускалась.

## Применение полей: согласованные правила имени и времени

Автор: неизвестное имя заполняется непустым именем вместе с origin; это updated
и одна новая версия. То же имя с другим origin — no_change для автора, исходное
свидетельство остаётся в наблюдении. Другое непустое имя при неизвестном стабильном
ID — author_name_conflict: принятое имя/origin сохраняются, новое не теряется.
Ни profile, ни message_header, ни group_continuation не имеют автоматического приоритета.

Время: полная композиционная [таблица переходов](database.md#полная-таблица-времени-согласованная-политика)
определяет каждый исход unknown/date/minute/second и пояс. Неоднозначность не
равнозначна противоречию. Сначала рассчитываются решения по отдельным полям,
затем единый result: допустимое изменение текста применяется даже при конфликте
имени/времени. Одно наблюдение создаёт не более одной новой версии.

Новое неизвестное сообщение создаётся только по present; невозможность прочитать
текст не означает удаление. Полное изменение известного текста фиксируется
last_content_change_detected_at, но не выдаётся за подтверждённое авторское редактирование.
Последнее подтверждение источника имеет отдельную last_source_edit_detected_at;
source_edited_at — только источник, не время наблюдения или записи.

Точный валидный retry ищется до проверок состояния, области и давности; другой
payload с тем же ключом — IdempotencyConflictError. Новый более старый observed_at
того же сообщения отклоняется целиком; равные времена разных ключей применяются в порядке приёма.
Возраст публикации не ограничивает запись: старое сообщение, прочитанное сейчас,
принимается, и порядок дат публикации при прокрутке истории произволен.
Время публикации сообщения никогда не используется вместо observed_at.
Новый run_id означает новый сбор, а не повтор операции прежнего запуска.

## Методы

| Метод | Результат и обязательства |
| --- | --- |
| `open_store(path, create=False, *, clock=None)` | Store; без create отсутствие файла — ошибка, родительский каталог должен существовать; clock управляет только служебным временем запусков |
| `start_run(scope, adapter, requested_period=None)` | run_id; отдельная транзакция, running/unknown |
| `observe(run_id, observation_key, observation)` | inserted/updated/no_change; одна атомарная транзакция, retry прежде running/области/давности; существующее сообщение объединяется по согласованным правилам |
| `finish_run(run_id, status, coverage_status='unknown', coverage_reason=None, error_code=None)` | RunRecord; только succeeded/failed, один переход из running |
| `mark_interrupted(run_id, coverage_status='unknown', coverage_reason=None)` | RunRecord; явное восстановление running после подтверждения отсутствия активного писателя |
| `get_message(key)` | MessageRecord с вложенной current_version или None; один снимок чтения |
| `list_versions(key)` | Полный list[MessageVersionRecord] по revision ASC, неизвестный ключ → [] |
| `list_run_observations(run_id)` | Полный list[ObservationRecord] по id ASC; историческая effective_revision, новый payload, диагностика; неизвестный run → RunNotFoundError, пустой → [] |
| `get_run(run_id)` | RunRecord либо RunNotFoundError |
| `close()` | Закрыть соединение; не завершает запуск успешно и не фиксирует незавершённую операцию |

Статус методов: open_store/close, context manager, start_run/get_run/finish_run/
mark_interrupted, observe и три метода чтения реализованы. Порядок, объём и
границы согласованности чтения определены в [контракте чтения](read-api.md).
Ошибки текущего API: ValidationError, RunNotFoundError, RunStateError,
DatabaseNotFoundError, UnsupportedSchemaError, StorageBusyError, StorageError,
ScopeMismatchError, IdempotencyConflictError, StaleObservationError.
Подробности безопасного открытия и фактические проверки: [этап v1](storage-schema-v1.md).

Предлагается context manager Store: выход закрывает соединение, исключение
откатывает текущую транзакцию. Автоматического finish_run на выходе нет.
Вызов finish_run/mark_interrupted на терминальном запуске — RunStateError;
исключение для идемпотентного повтора предусмотрено только у observe.

### Точный контракт реализованных запусков

- start_run возвращает int run_id; область RunScope, adapter и период после создания
  не изменяются ни одной публичной операцией. Начало running/unknown, finished_at=NULL.
- get_run возвращает frozen RunRecord со всеми 13 полями runs; даты возвращаются
  как aware datetime UTC, status/coverage/adapter — enum. Неизвестный положительный
  run_id → RunNotFoundError; неверный тип/диапазон (включая bool) → ValidationError.
- finish_run допускает только succeeded/failed. running/interrupted как цель
  finish_run → RunStateError; interrupted достигается только mark_interrupted.
- Любой терминальный запуск при новом завершении → RunStateError, даже с теми же
  аргументами. При потере ответа результат проверяется get_run, не повтором finish.
- Без периода допустим только coverage=unknown, даже partial запрещён. Это правило
  API строже CHECK v1, который запрещает без периода только complete; DDL не менялся.
- partial/complete требуют непустого, не состоящего только из пробелов основания;
  complete разрешён только succeeded с периодом. Unknown может иметь необязательное
  осмысленное основание. Строка основания сохраняется без изменения. SQL-успех не доказательство полноты.
- failed требует непустой error_code, для других статусов error_code запрещён.
  За отсутствие секретов в основании/коде отвечает вызывающий модуль; ошибки API
  не включают входные значения в собственную диагностику.
- Служебное время берётся из datetime.now(UTC), не из периода и не из публикаций.
  Для тестов clock — функция без аргументов, возвращающая aware datetime; open/get
  её не вызывают. На запись время приводится к UTC и формату с шестью знаками микросекунд.
  Если часы завершения раньше started_at — ValidationError без изменений, без
  подстановки выдуманного времени; равное время допустимо.
- Каждая запись — отдельные BEGIN IMMEDIATE/COMMIT/ROLLBACK. Ошибка валидации,
  перехода или SQL не оставляет частичных строк/изменений. Timeout/LOCKED/BUSY →
  StorageBusyError, другие SQL-ошибки → StorageError. Истёкшее ожидание не делает
  запуск failed автоматически. Прямые SQL-изменения таблиц вне API не поддерживаются.
- mark_interrupted меняет только выбранный running и только по явному вызову после
  подтверждения отсутствия активного исполнителя. Возраст запуска не доказывает сбой;
  open_store не восстанавливает статусы. Это не recovery журнала SQLite.

[Выполненный этап и команды проверок](run-lifecycle.md).

`ObservationResult(message_id, observation_id, result, effective_revision, conflicts)`.
result: inserted/updated/no_change; conflicts: tuple кодов
author_name_conflict/message_time_conflict/message_time_ambiguous/
source_edit_evidence_conflict/source_edit_unkeyed.
Точный повтор возвращает те же значения.
RunRecord/MessageRecord используют имена полей из [словаря БД](database.md).

## Ошибки

| Ошибка | Условие, эффект |
| --- | --- |
| ValidationError | Неверная форма, время, enum, пустые ID; записи нет |
| DatabaseNotFoundError | create=False и файла нет; файл не создаётся |
| UnsupportedSchemaError | Более новая/чужая/несовместимая схема; изменений нет |
| RunNotFoundError | Запуска нет |
| RunStateError | Новая запись в завершённый запуск или неверный переход |
| ScopeMismatchError | Наблюдение другого чата/источника/пространства |
| IdempotencyConflictError | Тот же ключ операции, другой сравнимый вход |
| StaleObservationError | Новая операция старше last_seen_at сообщения |
| StorageBusyError | Истекло ожидание блокировки |
| StorageError | Остальные ошибки SQLite/IO/целостности, с исходной причиной без payload в сообщении |

Никакая ошибка не возвращается как успешная запись. Транзакция откатывается,
включая ошибки COMMIT. Диск/IO могут мешать даже записи failed: тогда запуск
останется running для явного восстановления, а ошибка сообщается вызывающему модулю.

## Ответственность

Адаптер отвечает за принадлежность текста конкретному сообщению, полный ключ,
complete/partial, origin имени, разбор относительных дат и подтверждение пояса.
Хранилище отвечает за валидацию, сравнение, сохранение исходных наблюдений,
целостность, историю, ошибки и транзакции; не доказывает истинность прочитанного.
Вызывающий модуль отвечает за жизненный цикл запуска, хранение стабильного ключа
при повторе операции и обоснование полноты. [Конфликты](decisions/002-conflicts-and-order.md)
не должны разрешаться неявной шкалой доверия к источникам.
