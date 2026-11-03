# Контракты модулей

Все модели, имена методов и конкретные политики ниже **предложены**, не реализованы.
Базовые утверждённые требования перечислены в [решении 001](decisions/001-storage-scope.md).

## Входные модели

`MessageKey(source_system, identity_namespace, chat_id, source_message_id)`:
непустые строки, source_system=max, identity_namespace=max_link. ID case-sensitive.

`RunScope(source_system, identity_namespace, chat_id)` и
`RequestedPeriod(requested_from, requested_to)` — один чат, один период [from,to).
Период целиком отсутствует либо обе границы aware и from < to.

`TextReading(state, value)`:
- `absent`: value отсутствует;
- `partial`: value — исходная частично прочитанная строка;
- `complete`: value — исходная полная строка, включая `''`.
`complete` — явное подтверждение адаптером полного чтения именно этого сообщения.

`AuthorReading(name, origin)` необязателен. Если задан — непустое имя и один из
`message_header|profile|group_continuation`. Стабильного ID автора нет. Пустое имя
не означает удаление известного автора; адаптер передаёт отсутствие AuthorReading.

`MessageTimeReading(raw, value, precision, zone)` необязателен:
- raw — непустая строка исходного отображения;
- unknown: value и zone отсутствуют;
- date: value `YYYY-MM-DD`;
- minute: value `YYYY-MM-DDTHH:MM`;
- second: value `YYYY-MM-DDTHH:MM:SS`;
- zone — подтверждённый offset либо отсутствует; при date предлагается только NULL.
Дата/время проверяются календарно, не только регулярным выражением. При date без
zone вся временная группа трактуется как локальная дата, а не полночь UTC.
Относительные даты и часовой пояс определяет адаптер по контексту observed_at;
неразрешённое «вчера» сохраняется raw с precision=unknown.

`MessageObservation(key, observed_at, text, author, message_time)`.
observed_at — aware datetime; text — обязательная модель даже для absent;
author/message_time отсутствуют целиком или валидны. Неизвестные поля отклоняются.

payload_json содержит `contract_version=1`, `text` (state/value), `author`
(name/origin либо null), `message_time` (raw/value/precision/zone либо null).
Отсутствующий optional-блок канонизируется в null; отсутствующий text.value — в null.
Ключ сообщения и observed_at хранятся в отдельных столбцах и тоже участвуют
в проверке повтора. Не включаются произвольные метаданные, ссылки, HTML и секреты.
Сравнение JSON семантическое по этому каноническому представлению, строки точные.

## Методы

| Метод | Результат и обязательства |
| --- | --- |
| `open_store(path, create=False)` | Store; без create отсутствие файла — ошибка, родительский каталог должен существовать |
| `start_run(scope, adapter, requested_period=None)` | run_id; отдельная транзакция, running/unknown |
| `observe(run_id, observation_key, observation)` | ObservationResult; одна атомарная транзакция, повтор проверяется прежде running/давности |
| `finish_run(run_id, status, coverage_status='unknown', coverage_reason=None, error_code=None)` | RunRecord; только succeeded/failed, один переход из running |
| `mark_interrupted(run_id, coverage_status='unknown', coverage_reason=None)` | RunRecord; явное восстановление running после подтверждения отсутствия активного писателя |
| `get_message(key)` | MessageRecord с текущей версией или None |
| `list_versions(key)` | Снимки по revision, без изменения БД |
| `list_run_observations(run_id)` | Наблюдения по id, включая no_change и конфликты |
| `get_run(run_id)` | RunRecord либо RunNotFoundError |
| `close()` | Закрыть соединение; не завершает запуск успешно и не фиксирует незавершённую операцию |

Предлагается context manager Store: выход закрывает соединение, исключение
откатывает текущую транзакцию. Автоматического finish_run на выходе нет.
Вызов finish_run/mark_interrupted на терминальном запуске — RunStateError;
исключение для идемпотентного повтора предусмотрено только у observe.

`ObservationResult(message_id, observation_id, result, effective_revision, conflicts)`.
result: inserted/updated/no_change; conflicts: пустой список либо коды
author_name_conflict/message_time_conflict. Точный повтор возвращает те же значения.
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
