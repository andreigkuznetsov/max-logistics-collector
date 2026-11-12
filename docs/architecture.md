# Архитектура

Эксперимент E1: `experiment` → `max_browser`/Playwright → MessageObservation →
публичный Store под managed_open/gate. [Схема и фактический статус](e1-runtime.md).
Два реальных прохода на 8690ee6 подтверждены для 14 ключей, coverage unknown;
[приёмка](e1-acceptance.md) не означает полноту или регулярный сбор. Сам E1 не менял
v1; последующий слитый #45 добавил явное расширение v2 происхождения автора.
[Текущий статус и открытые расширения](implementation-status.md).

Актуальный согласованный проект эксплуатации: [backup и повторный сбор](backup-restore.md).
Модули backup/catalog/restore/activation реализованы как библиотечные B1–B4;
B5 координирует backup и план повторного периода, run_recovery разрешает running.
Они используют managed owner/gate, Store и health, не параллельную регистрацию.
[Статусы, API и доказательства](implementation-status.md). Автоматическое journal
recovery отложено; регулярного MAX-сборщика и пользовательского B6 в main нет.

## Согласованные границы

Хранилище использует стандартный `sqlite3`, без ORM; ядро не требует сторонних
runtime-зависимостей. Экспорт первого реестра #53 отдельно использует optional
`report` (openpyxl/et-xmlfile), не меняет схему и не читает MAX. Четыре таблицы:
`messages`, `message_versions`, `observations`, `runs` — исходная v1; явное v2
расширяет контракт происхождения автора, не мигрирует при обычном открытии.
Явное расширение каталога v3 добавлено #55; рёбра/история ответов v4 интегрированы #59
в main02da317 после общего аудита79/fix80. [Контракт v4](reply-storage-v4.md).
Новая БД создаётся в v1; обычное открытие не выполняет неявных миграций. БД на локальном диске,
последовательная запись, одна атомарная транзакция на наблюдение.

Хранилище не подключается к MAX и не отправляет сообщения. Состояния доступности
и свидетельства редактирования передаются как входные данные хранилища;
подтверждение удаления в реальном MAX не реализовано. Экспериментальный браузер
уже существует (#22/#45); официальный
бот, полная классификация/аналитические отчёты и планировщик — вне этого этапа.
[Первое окно](desktop-cases.md) добавляет ручной слой случаев v5, явное объединение
и отмену; автоматическое создание/подсчёт нарушений R03 ещё не реализованы.
Есть синтаксический парсер и
[предварительный Excel-реестр #53](message-register.md): по дате сообщения,
с CLI/API справочника и уникальной датой ±10 дней (#55), без связей ответов;
это не весь договор MVP. Текущая иерархия не доказывает историю на дату рейса.
Backup/restore реализованы в библиотечном API,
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
| `message_register.py` / `flight_candidates.py` | Публичный снимок сохранённого набора, синтаксические кандидаты; v4 добавляет входящие ответы и лист детализации к предварительному реестру | managed_open, period_trial.snapshot, optional openpyxl; без записи Store и запуска MAX |
| `terminal_catalog.py` / `catalog_import.py` / `storage/catalog.py` | Именованный лист, preview/явный атомарный apply, история текущей иерархии; расширение v2→v3 после проверенного backup | Существующие Store/managed gate, optional openpyxl; исходные сообщения не изменяются |
| Экспериментальный браузер | Ограниченное чтение MAX, свежие ключи, авторы | max_browser/experiment/reply_author уже в main; не регулярная эксплуатация |
| collection_workflow.py | Реализованный координатор B5: запуски, backup и план периода | managed, backup_catalog, storage |
| run_recovery.py | Реализованный maintenance running и handoff B5 | managed, collection_workflow |
| backup.py / backup_catalog.py | Проверка копии, публикация latest/previous и ротация | managed owner, storage.health, private_files |
| restore_candidate.py / restore_activation.py | Кандидат READY и явное переключение descriptor | managed, backup_catalog, descriptor_control |
| Будущий регулярный исполнитель | Вызовы адаптера и библиотечных API, решение о полноте MAX | Реализация позже |

```mermaid
flowchart LR
    CLI[cli.py: реализован] --> META[Метаданные пакета]
    CALL[Регулярный исполнитель: будущий] --> AD[Браузерный прототип существует; регулярная приёмка впереди]
    EXP[Разовый эксперимент: реализован] --> AD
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
Базовый `cli.py` не вызывает хранилище, в том числе без аргументов. Отдельный
CLI `message_register` читает только явно заданный сохранённый trial под gate.
Для базового CLI сохраняются
stdout/код 0 для справки и версии, stderr/код 2 для неизвестных аргументов,
UTF-8 и запрет сокращений параметров.

Будущий пользовательский маршрут и единица нарушения заданы
[единым договором MVP](analytics-reporting-requirements.md#требования-mvp).
Он не реализуется этой диаграммой: дата рейса, внутреннее окно сообщений и
проверка поздних ответов имеют разные границы. [Фактическое соответствие](mvp-requirements-status.md).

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
