# Проект базы данных

Статус: четыре таблицы и базовые инварианты **согласованы**, конкретный словарь,
ограничения и политика конфликтов ниже **предложены**. SQL и миграции не реализованы.
Все имена здесь совпадают с [моделями и API](module-contracts.md).

## ER-диаграмма

```mermaid
erDiagram
    runs ||--o{ observations : scope_and_run
    messages ||--o{ observations : identity
    messages ||--|{ message_versions : revisions
    observations ||--o| message_versions : creates
    message_versions ||--|{ observations : effective_state
    runs {
        INTEGER id PK
        TEXT source_system
        TEXT identity_namespace
        TEXT chat_id
        TEXT adapter
        TEXT status
        TEXT coverage_status
    }
    messages {
        INTEGER id PK
        TEXT source_system
        TEXT identity_namespace
        TEXT chat_id
        TEXT source_message_id
    }
    observations {
        INTEGER id PK
        INTEGER run_id FK
        INTEGER message_id FK
        TEXT observation_key
        INTEGER effective_revision FK
    }
    message_versions {
        INTEGER message_id PK,FK
        INTEGER revision PK
        INTEGER created_by_observation_id FK
    }
```

Цикл «наблюдение создаёт версию — наблюдение указывает действующую версию»
намеренный, с отложенным FK; порядок вставки определён ниже. Обязательные
связи диаграммы описывают зафиксированное состояние, не промежуточные SQL-операции.

## Общие представления

`INTEGER` — внутренние ключи/счётчики; `TEXT COLLATE BINARY` — внешние ID,
строки и enum. Все столбцы обязательны, кроме явно отмеченных `NULL`.
Пустые внешние ID запрещены, регистр/нули/пробелы автоматически не меняются.
Время наблюдения и записи — единый UTC-формат с фиксированной точностью
`YYYY-MM-DDTHH:MM:SS.ffffffZ`, после проверки aware datetime в API.
Это точность представления часов приложения, не гарантия точности самих часов.

## Словарь полей

### runs

| Поле | Тип / NULL | Смысл и источник |
| --- | --- | --- |
| `id` | INTEGER PK | Генерирует БД |
| `source_system` | TEXT | Вызывающая сторона; только `max` |
| `identity_namespace` | TEXT | Вызывающая сторона; сейчас только `max_link` |
| `chat_id` | TEXT | Проверенный ID чата, вызывающая сторона |
| `adapter` | TEXT | `browser` или `bot`, происхождение данных |
| `started_at` | TEXT | Часы хранилища при start_run |
| `finished_at` | TEXT / NULL | Часы хранилища при завершении/восстановлении; NULL пока running |
| `status` | TEXT | `running`, `succeeded`, `failed`, `interrupted` |
| `requested_from` | TEXT / NULL | Вызывающая сторона, начало периода UTC |
| `requested_to` | TEXT / NULL | Вызывающая сторона, исключающая граница UTC |
| `coverage_status` | TEXT | Решение вызывающей стороны: `unknown`, `partial`, `complete`; по умолчанию unknown |
| `coverage_reason` | TEXT / NULL | Обоснование оценки полноты, безопасный текст вызывающей стороны |
| `error_code` | TEXT / NULL | Безопасный код ошибки, без traceback/авторизации |

### messages

| Поле | Тип / NULL | Смысл и источник |
| --- | --- | --- |
| `id` | INTEGER PK | Генерирует БД |
| `source_system` | TEXT | Из области запуска, max |
| `identity_namespace` | TEXT | Из области запуска, max_link |
| `chat_id` | TEXT | Из области запуска |
| `source_message_id` | TEXT | Проверенный ID сообщения, адаптер |
| `first_seen_at` | TEXT | Минимум observed_at принятых наблюдений, хранилище |
| `last_seen_at` | TEXT | Максимум observed_at принятых наблюдений, хранилище |

### observations

| Поле | Тип / NULL | Смысл и источник |
| --- | --- | --- |
| `id` | INTEGER PK AUTOINCREMENT | Генерирует БД; одновременно устойчивый порядок применения |
| `run_id` | INTEGER | Передаёт вызывающий модуль |
| `message_id` | INTEGER | Определяет хранилище по полному ключу |
| `source_system` | TEXT | Область входного наблюдения; дублируется для составного FK |
| `identity_namespace` | TEXT | Область входного наблюдения; для FK |
| `chat_id` | TEXT | Область входного наблюдения; для FK |
| `observation_key` | TEXT | Непустой ключ операции вызывающей стороны, уникальный внутри запуска |
| `observed_at` | TEXT | Момент чтения адаптером, не время сообщения |
| `recorded_at` | TEXT | Момент принятия записи, часы хранилища |
| `payload_json` | TEXT | Канонический JSON входных полей, формирует хранилище без изменения строк |
| `result` | TEXT | `inserted`, `updated`, `no_change`, вычисляет хранилище |
| `effective_revision` | INTEGER | Версия после применения наблюдения, вычисляет хранилище |
| `conflicts_json` | TEXT | JSON-массив кодов конфликтов; `[]` при отсутствии; вычисляет хранилище |

### message_versions

| Поле | Тип / NULL | Смысл и источник |
| --- | --- | --- |
| `message_id` | INTEGER, часть PK | Сообщение, хранилище |
| `revision` | INTEGER, часть PK | Номер от 1; предыдущий + 1 |
| `created_by_observation_id` | INTEGER | Наблюдение, создавшее этот снимок |
| `recorded_at` | TEXT | Часы хранилища при создании снимка |
| `text` | TEXT / NULL | Последний полностью прочитанный текст; NULL — пока неизвестен, `''` — известное отсутствие текста |
| `author_name` | TEXT / NULL | Принятое отображаемое имя; адаптер, без выдуманного ID |
| `author_name_origin` | TEXT / NULL | `message_header`, `profile`, `group_continuation`; происхождение принятого имени |
| `message_time_raw` | TEXT / NULL | Исходное представление принятого времени, адаптер |
| `message_time_value` | TEXT / NULL | Структурированное локальное значение без выдуманных компонентов, адаптер |
| `message_time_precision` | TEXT | `unknown`, `date`, `minute`, `second` |
| `message_time_zone` | TEXT / NULL | Подтверждённый offset `+HH:MM`/`-HH:MM`, либо NULL; адаптер |

Стабильного `author_id` нет: его получение не подтверждено. Для поиска текущего
снимка используется максимальная revision; отдельной изменяемой копии текста нет.

## PK, FK и принадлежность

Предложены таблицы STRICT, явные NOT NULL и следующие ограничения:

- messages: UNIQUE `(source_system, identity_namespace, chat_id, source_message_id)`;
  UNIQUE `(id, source_system, identity_namespace, chat_id)` для составной ссылки.
- runs: UNIQUE `(id, source_system, identity_namespace, chat_id)`.
- observations: UNIQUE `(run_id, observation_key)` и UNIQUE `(id, message_id)`.
- message_versions: PK `(message_id, revision)`;
  UNIQUE `created_by_observation_id` — одно наблюдение создаёт не более одной версии.
- observations FK `(run_id, source_system, identity_namespace, chat_id)` →
  runs с теми же столбцами; FK `(message_id, source_system, identity_namespace, chat_id)`
  → messages. Они гарантируют общий источник, пространство и чат запуска/сообщения.
- message_versions FK `message_id` → messages.id; FK
  `(created_by_observation_id, message_id)` → observations `(id, message_id)`.
- observations FK `(message_id, effective_revision)` → message_versions
  `(message_id, revision)` **DEFERRABLE INITIALLY DEFERRED**.
- Удаление связанных строк — NO ACTION, без каскадного удаления истории.

Версия через создающее наблюдение принадлежит правильному сообщению, а наблюдение
через составные FK — правильному запуску и чату. Нельзя связать revision другого
сообщения, даже если номер совпал. `PRAGMA foreign_keys=ON` на каждом соединении.

CHECK: допустимые enum; revision > 0; непустые ключи; first_seen_at <= last_seen_at;
обе границы периода NULL либо обе заданы и from < to; finished_at NULL ровно при
running; согласованные пары имени/происхождения; unknown-время не имеет value/zone;
известная precision требует value и raw. Для полного формата времени и JSON есть
валидация API; структурную корректность JSON дополнительно проверяет `json_valid`.
Проверяется доступность STRICT/JSON на фактической SQLite до инициализации.

Сочетания статуса/полноты из [collection.md](collection.md) также закрепляются CHECK:
running допускает только unknown; complete — только succeeded с заданным периодом
и непустым reason; partial требует reason; failed требует error_code, остальные
статусы его не имеют. Политика этого ограничения пока предложена.

PK/UNIQUE создают свои индексы. Дополнительно: observations `(message_id, id)` и
`(message_id, observed_at)`; индекс по created_by_observation_id уже уникальный.
Отдельный индекс run_id избыточен: он первый в UNIQUE `(run_id, observation_key)`.
Непрерывность revision, соответствие result предыдущему снимку и неизменяемость
истории обеспечиваются транзакционным API, не объявляются гарантией одних FK.
Прямое изменение таблиц внешними инструментами вне поддерживаемого API не допускается.

## NULL и сравнение

NULL в снимке — значение ещё не установлено. Отсутствующий/partial вход не стирает
его. Исходные наблюдения хранят отсутствие отдельно от пустой строки.

Новая версия создаётся при изменении принятого кортежа:
`(text, author_name, author_name_origin, message_time_value, message_time_precision, message_time_zone)`.
При том же имени другое происхождение сохраняется только в наблюдении: origin
снимка остаётся свидетельством принятого имени. Один лишь новый формат time_raw
не создаёт версию; он остаётся в payload_json. При создании версии по другому полю
не заменяем time_raw без изменения принятой временной группы.

Текст сравнивается точно, без strip/Unicode-нормализации/схлопывания пробелов.
Полное чтение с text=`''` разрешает заменить прежний текст; предыдущая версия
сохраняется. Partial-текст сохраняется только в наблюдении.

**Предложение по автору:** первое непустое имя принимается вместе с origin.
Разные непустые имена — конфликт `author_name_conflict`: старое принятое значение
сохраняется, новое целиком остаётся в payload_json. Источники не ранжируются.
Если одновременно изменился текст, новая версия получает новый текст и прежнее имя.
Конфликт не отклоняет всё наблюдение. Автоматического разрешения и API исправления
имени в этом PR нет; политика требует согласования.

**Предложение по времени:** принимать заполнение неизвестного времени и совместимое
уточнение. Значения совместимы, если совпали компоненты до прежней точности,
а пояса одинаковы либо ранее пояс был неизвестен и адаптер подтвердил пояс
того же локального представления. Ухудшение точности не заменяет снимок.
Разные известные offset либо противоречащие дата/час/минута —
`message_time_conflict`, даже если новое значение точнее: оставить прежнюю группу,
сохранить новую в наблюдении. Не конвертировать неизвестный пояс в UTC.
Совместимость на границе суток и ошибочное чтение нельзя разрешать догадками.

## Идемпотентность и порядок

Сначала валидируется форма запроса и строится сравнимое входное представление.
Далее внутри транзакции ищется `(run_id, observation_key)` **до** проверки статуса
запуска и давности. Сравниваются полный ключ сообщения, нормализованный observed_at
и payload_json. JSON: фиксированная версия контракта 1, известные ключи, сортировка
ключей, сохранение строк; порядок ключей входного объекта несущественен.
recorded_at/result/conflicts/revision не входят: это вычисленные результаты.

Точный повтор возвращает исходный результат, включая conflicts и revision,
не обновляя last_seen и не создавая запись, даже для завершённого запуска.
Отличие входных данных с тем же ключом — IdempotencyConflictError.

Для новой операции: запуск running, observed_at >= messages.last_seen_at.
Более старое наблюдение → StaleObservationError, без частичных изменений.
Одинаковое observed_at допустимо: порядок применения определяется observations.id,
то есть порядком успешной последовательной записи. Это не утверждение о порядке
редактирования сообщений в MAX. Отклонённое наблюдение должен удержать вызывающий
модуль; успешное сохранение ему не возвращается.

```mermaid
flowchart TD
    A[Валидный вход] --> B{Ключ операции уже есть?}
    B -->|Да| C{Вход совпадает?}
    C -->|Да| D[Вернуть сохранённый результат без записи]
    C -->|Нет| E[Ошибка конфликта ключа]
    B -->|Нет| F[Проверить running и давность]
    F --> G{Новое сообщение?}
    G -->|Да| H[inserted: версия 1]
    G -->|Нет| I[Объединить известные поля]
    I --> J{Принятое состояние изменилось?}
    J -->|Да| K[updated: новая версия]
    J -->|Нет| L[no_change: прежняя версия]
    H --> M[Записать наблюдение и seen атомарно]
    K --> M
    L --> M
```

## Последовательность атомарной записи

```mermaid
sequenceDiagram
    participant C as Вызывающий модуль
    participant S as Хранилище
    participant D as SQLite
    C->>S: observe(run_id, observation_key, observation)
    S->>D: BEGIN IMMEDIATE
    S->>D: Проверка повтора, запуска, области и давности
    S->>D: При необходимости INSERT messages
    S->>S: Вычислить revision и conflicts
    S->>D: INSERT observations с effective_revision
    Note over D: FK на версию отложен до COMMIT
    S->>D: При inserted/updated INSERT message_versions
    S->>D: UPDATE messages first_seen_at/last_seen_at
    alt Все ограничения выполнены
        S->>D: COMMIT, включая отложенный FK
        S-->>C: ObservationResult
    else Ошибка на любом этапе или COMMIT
        S->>D: ROLLBACK
        S-->>C: Явная ошибка
    end
```

При no_change referenced revision уже существует. При inserted/updated наблюдение
вставляется первым, версия — второй, а отложенная обратная ссылка проверяется на
COMMIT. Внешние читатели не видят промежуточного состояния. Повтор не доходит до INSERT.

## Версия схемы

Предлагается `PRAGMA user_version=1`, устанавливаемый в одной транзакции с DDL.
Согласовано: более новая или чужая схема отклоняется без изменений.
Сначала чтение версии/структуры; никакой смены journal_mode и миграций до проверки.
Версия 0 разрешает инициализацию только действительно пустой БД; чужие таблицы,
неожиданная структура при версии 1 и версии вне поддерживаемого набора — отказ.
Не использовать `CREATE TABLE IF NOT EXISTS` как замену проверки структуры.
Поддержка перехода с v1 на v2 и downgrade не входят в этот проектный PR.
