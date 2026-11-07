# Архитектура

Эксперимент E1: `experiment` → `max_browser`/Playwright → MessageObservation →
публичный Store под managed_open/gate. [Схема и фактический статус](e1-runtime.md).
Два реальных прохода на 8690ee6 подтверждены для 14 ключей, coverage unknown;
[приёмка](e1-acceptance.md) не означает полноту или регулярный сбор. SQL-схема v1 не меняется.

Актуальный согласованный проект эксплуатации: [backup и повторный сбор](backup-restore.md).
Модули backup/catalog/restore/activation реализованы как библиотечные B1–B4;
B5 координирует backup и план повторного периода, run_recovery разрешает running.
Они используют managed owner/gate, Store и health, не параллельную регистрацию.
[Статусы, API и доказательства](implementation-status.md). Автоматическое journal
recovery отложено; регулярного MAX-сборщика и пользовательского B6 в main нет.

## Согласованные границы

Стандартный `sqlite3`, без ORM и новых runtime-зависимостей. Четыре таблицы:
`messages`, `message_versions`, `observations`, `runs`. БД на локальном диске,
последовательная запись, одна атомарная транзакция на наблюдение.

Хранилище не подключается к MAX и не отправляет сообщения. Состояния доступности
и свидетельства редактирования передаются как входные данные хранилища;
получение их из реального MAX не реализовано. Браузер, официальный
бот, парсинг рейсов, сущность «нарушение», классификация, отчёты, Excel, GUI,
планировщик — вне реализации main. Backup/restore реализованы в библиотечном API,
но не означают готовую пользовательскую эксплуатацию.

## Реализованные модули и будущий адаптер

| Модуль | Обязанности | Зависимости |
| --- | --- | --- |
| `storage/models.py` | Реализованы RunScope, RequestedPeriod, RunRecord и enum запусков | dataclasses, datetime, enum |
| `storage/observations.py` | Входные модели первого наблюдения, календарная валидация, канонический payload, ObservationResult | dataclasses, datetime, json, re, models |
| `storage/records.py` | Frozen-модели чтения MessageRecord/MessageVersionRecord/ObservationRecord, независимый payload | dataclasses, datetime, typing |
| `storage/sqlite.py` | Открытие, схема, запуски, наблюдения и версии; атомарная запись, retry и согласованное публичное чтение | sqlite3, pathlib, schema, errors, models, observations, merge, records |
| `storage/merge.py` | Чистые правила объединения текста/автора/времени/свидетельств и доступности | dataclasses, models |
| `storage/schema.py` | Реализован DDL четырёх STRICT-таблиц и индексов v1 | Стандартная библиотека |
| `storage/errors.py` | Реализованы ошибки текущего API открытия | Стандартная библиотека |
| `cli.py` | Существующие справка, версия и диагностика | argparse, importlib.metadata; без открытия БД |
| Будущий адаптер | Чтение и интерпретация данных источника | Модели; реализация позже |
| collection_workflow.py | Реализованный координатор B5: запуски, backup и план периода | managed, backup_catalog, storage |
| run_recovery.py | Реализованный maintenance running и handoff B5 | managed, collection_workflow |
| backup.py / backup_catalog.py | Проверка копии, публикация latest/previous и ротация | managed owner, storage.health, private_files |
| restore_candidate.py / restore_activation.py | Кандидат READY и явное переключение descriptor | managed, backup_catalog, descriptor_control |
| Будущий регулярный исполнитель | Вызовы адаптера и библиотечных API, решение о полноте MAX | Реализация позже |

```mermaid
flowchart LR
    CLI[cli.py: реализован] --> META[Метаданные пакета]
    CALL[Регулярный исполнитель: будущий] --> AD[Адаптер browser или bot: будущий]
    CALL --> FLOW[collection_workflow.py: B5 реализован]
    FLOW --> STORE
    MAINT[run_recovery.py: реализован] --> FLOW
    AD --> OBS[storage/observations.py: модели реализованы]
    CALL --> STORE[storage/sqlite.py: основа, запуски, наблюдения]
    STORE --> MERGE[storage/merge.py: объединение реализовано]
    STORE --> OBS
    STORE --> MODEL[storage/models.py: модели запусков реализованы]
    STORE --> READ[storage/records.py: модели чтения реализованы]
    STORE --> DDL[storage/schema.py: реализован]
    STORE --> SQL[sqlite3]
    SQL --> DB[(Локальная SQLite)]
```

Импорт пакета, моделей или модуля хранения не создаёт соединение и каталоги.
Модели чтения и B5 реализованы; регулярный исполнитель MAX остаётся проектом.
CLI не вызывает хранилище, в том числе при запуске без аргументов. Сохраняются
stdout/код 0 для справки и версии, stderr/код 2 для неизвестных аргументов,
UTF-8 и запрет сокращений параметров.

## Разделение идентичности и способа получения

`source_system=max`, согласованное пространство ID ссылок — `max_link`.
`adapter=browser|bot` относится к запуску и происхождению наблюдений.
ID — регистрозависимые строки. Полный ключ сообщения:
`(source_system, identity_namespace, chat_id, source_message_id)`.

Совпадение ID browser/bot не подтверждено. Будущий bot не должен маркировать
непроверенные ID как `max_link`. Другое пространство потребует отдельного
утверждения; автоматического сопоставления по тексту, автору и дате нет.

Технические детали: [БД](database.md), [API](module-contracts.md).

## Проект источника доказательств coverage

[Контракт #41](period-coverage-contract.md) отделяет будущую проверку охвата
от чтения наблюдений и проверки формы Store. Схемы потоков решения находятся
в контракте; новые таблицы, поля и runtime-модули не вводятся. B5 продолжает
использовать только union заявленных succeeded/complete-интервалов; источник
доказательств ещё не реализован. Нынешний DOM не доказывает complete.

[history_probe](history-window-probe.md) — отдельный диагностический entrypoint
поверх существующего BrowserAdapter/browser_session и gate, без записи Store/run
или оценки coverage. Его подготовка не означает реализацию регулярного исполнителя.


Актуальное аддитивное расширение v3 и его взаимодействие с backup/restore:
[справочник терминалов, история, импорт и правило года](terminal-catalog.md).
Существующие сообщения и их история при импорте не изменяются.
