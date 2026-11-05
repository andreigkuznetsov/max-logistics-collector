# Первое наблюдение нового сообщения

Реализовано в этом этапе: входные frozen-модели MessageKey, TextReading,
AuthorReading, MessageTimeReading, AvailabilityReading, SourceEditEvidence,
MessageObservation, ObservationResult и Store.observe(run_id, observation_key, observation).
Схема v1 не изменена. Этот документ описывает начальный этап PR #8.
Последующим этапом добавлены [объединение и последующие версии](merge-observations.md):
новое наблюдение известного ключа теперь поддерживается, а не отклоняется.
В последующем этапе реализованы [get_message/list_versions/list_run_observations](read-api.md).

## Вход и результат

Полный ключ: (source_system=max, identity_namespace=max_link, chat_id,
source_message_id). Все ID и observation_key — непустые строки без NUL,
регистрозависимые, без strip и нормализации. Текст сохраняется посимвольно,
включая пробелы, переводы строк, Unicode и NUL. Неизвестные аргументы моделей
отклоняются конструктором; неверные значения — ValidationError.

TextReading обязателен: absent/None, partial/строка, complete/строка, включая ''.
Для нового сообщения availability должен быть present. В снимок попадает только
complete; absent/partial дают text=NULL. Частичный исходный текст остаётся в
payload_json; это не полное чтение и не редактирование. Ошибка извлечения при
видимом сообщении представляется present, absent/partial и reason_code=extraction_error.
Даже если вход ошибочно помечен complete, reason_code=extraction_error исключает
его текст из принятой версии: text=NULL означает неизвестный полный текст,
не подтверждённое отсутствие текста и не достоверную пустую строку. Availability
остаётся present; исходные text.state/value и availability.reason_code сохраняются
без подмены в payload_json наблюдения. Это то же правило, что при merge:
последующая ошибка не затирает известный текст. Успешное complete, включая '',
впоследствии заполняет неизвестный текст новой версией без метки обнаруженного
изменения содержимого. Существующая история автоматически не переписывается.
Автор/время опциональны и не выдумываются. Неизвестное время может сохранять raw,
но не имеет value/zone. Известная локальная дата/минута/секунда валидируется
календарно и сохраняет точность; UTC/секунды не достраиваются. Пояс date запрещён.

observed_at — aware-время чтения; нормализуется в UTC. recorded_at — часы
хранилища (тот же управляемый clock, что у запусков), один вызов на новую запись.
Давность публикации не ограничивает сохранение; период запуска не используется
как фильтр времени публикации или observed_at. first_seen_at=last_seen_at=
last_present_at=observed_at. При первичном заполнении last_content_change_detected_at=NULL.
При достоверном source_edit с event_key принимается свидетельство и время его
обнаружения observed_at; edited_time — только явно переданные данные источника.
Без event_key свидетельство остаётся в payload, conflicts содержит source_edit_unkeyed,
поля идентифицированного события снимка остаются NULL. Это поддержка входного
контракта, не подтверждение возможностей MAX/web.

ObservationResult — frozen-снимок message_id, observation_id, result='inserted',
effective_revision=1, conflicts (неизменяемый tuple кодов). Точный retry возвращает
тот же результат, включая исходную диагностику, а не новый no_change.

## Транзакция, retry и жизненный цикл

```mermaid
sequenceDiagram
    participant C as Вызывающий модуль
    participant S as Store
    participant D as SQLite
    C->>S: observe(run_id, observation_key, observation)
    S->>S: Валидация и канонизация входа
    S->>D: BEGIN IMMEDIATE
    S->>D: Поиск (run_id, observation_key)
    alt Точный повтор ключа, observed_at и payload
        D-->>S: Сохранённый результат
        S->>D: COMMIT без изменения записей
        S-->>C: Исходный ObservationResult
    else Прежний ключ с другим входом
        S->>D: ROLLBACK
        S-->>C: IdempotencyConflictError
    else Новый ключ
        S->>D: Проверка запуска, области, running и отсутствия сообщения
        S->>D: INSERT messages
        S->>D: INSERT observations (effective_revision=1)
        S->>D: INSERT message_versions (revision=1)
        alt Все записи и deferred FK корректны
            S->>D: COMMIT
            S-->>C: inserted
        else Ошибка проверки, SQL или COMMIT
            S->>D: ROLLBACK всей операции
            S-->>C: Ошибка без частичного результата
        end
    end
```

observations ссылается на сообщение и область runs составными FK; версия ссылается
на (observation_id, message_id). Обратная ссылка наблюдения на (message_id, revision)
отложена до COMMIT. Сообщение, наблюдение и версия не могут сохраниться частично.
Точный валидный retry проверяется до running/области/поддержки нового наблюдения.
Сравниваются полный ключ, нормализованный observed_at и семантический JSON v1:
text, author, message_time, availability, source_edit, включая вложенные поля.
Отсутствующие optional-блоки — null. recorded_at, result, revision, conflicts
не входят в сравнение. Retry не вызывает часы и не меняет first/last_seen.
Завершённый запуск принимает только точный retry, новое наблюдение — RunStateError.
Неизвестный запуск — RunNotFoundError; чужая область — ScopeMismatchError.
После потери ответа повторять с тем же сохранённым observation_key и входом.
Новый ключ не является retry. Потеря run_id при start_run остаётся Issue #7.

Ошибки SQLite/блокировки и закрытие — как у операций запусков. Автоматического
прерывания, обнаружения активного исполнителя и восстановления журналов нет.

## Проверки и ограничения

Тесты: tests/test_storage_observations.py, только временные файловые БД и
синтетические данные. Проверяются связи записей, повтор после reopen/finish,
конфликт каждого блока входа, ошибка после каждого INSERT и реальный отказ COMMIT
по deferred FK, отсутствие изменений включая sqlite_sequence, регистр и Unicode,
absent/partial/пустой complete, неизвестные поля и неподдерживаемый сценарий.
Регрессии review закреплены постоянными тестами: после отказа deferred COMMIT
то же соединение успешно сохраняет корректное наблюдение; запрет COMMIT через
SQLite authorizer на точном retry не возвращает успех, после снятия запрета
возвращается исходный результат без изменения БД. Валидные изменения вложенных
author.origin, message_time.same_context_confirmed/raw/value/precision/zone,
availability.evidence и source_edit.event_key/raw/edited_time дают
IdempotencyConflictError и полный неизменный снимок таблиц.
Результаты и команды: [testing.md](testing.md#этап-первого-наблюдения).
Согласованные правила объединения имени/времени реализованы последующим этапом,
без переопределения решений. MAX, браузер, GUI, расписание, отчёты и реальное удаление не проверялись.
Recovery журналов и Issue #7 обязательны до реального сбора. Windows Server
2019/2022 не считаются проверенными.
Аварийное завершение процесса и физические ошибки диска этим этапом не проверялись;
искусственный запрет COMMIT не является проверкой этих отказов.
