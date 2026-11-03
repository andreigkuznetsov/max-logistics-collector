# Объединение наблюдений существующего сообщения

Реализованы в этом этапе новые наблюдения существующего полного MessageKey,
результаты updated/no_change, неизменяемые последующие версии, проверка давности
и принятые правила конфликтов. Первое наблюдение и точный retry сохранены.
DDL v1 и CLI не менялись. Это продолжение Issue #3, а не её завершение.

## Согласованные правила и тесты

| Правило | Принятое поведение | Тест в test_storage_merge.py |
| --- | --- | --- |
| Повтор ключа | Полный ключ, UTC observed_at и payload совпали: исходный результат до статуса/давности, без записи | test_retry_updated_and_no_change_after_newer_and_finish |
| Прежний ключ, другой вход | IdempotencyConflictError, без изменений | Тот же тест и регрессии test_storage_observations.py |
| Снимок не изменился | Новое наблюдение no_change с прежней effective_revision; версия не вставляется | test_no_change_seen_and_history |
| Полный изменённый текст | Точная строка, включая пустую, становится новым текстом; прежняя версия остаётся | test_changed_text_versions_and_reopen, test_full_empty_text_and_conflicting_author |
| Absent/partial/extraction_error | Не стирают и не изменяют полный текст; исходный вход остаётся в payload | test_incomplete_does_not_erase |
| Неизвестные поля | Известные text/author/time заполняются; NULL→текст не выдаётся за обнаруженное редактирование | test_fill_unknown_fields_is_not_detected_edit |
| Конфликт имени | Принятое имя/origin сохраняются, author_name_conflict в наблюдении; новый текст применяется | test_full_empty_text_and_conflicting_author |
| То же имя, другой origin | Не меняет принятый origin; новый origin остаётся в наблюдении | test_same_author_new_origin_no_version |
| Время | Три последовательные таблицы database.md; по умолчанию контекст false; raw сам по себе не создаёт версии | test_all_precision_pairs_default_context, test_zone_context_table, test_raw_only_changes_stay_in_observation_even_when_text_changes |
| Неоднозначность/конфликт времени | Принятая временная группа сохраняется, диагностика не блокирует текст | test_time_conflict_does_not_cancel_text_or_replace_raw |
| Порядок | Только observed_at того же сообщения против его last_seen; равные допускаются | test_stale_equal_times_per_message_and_old_publication |
| Изменение знаний и событие источника | Разные метки; event_key ищется по всей истории этого сообщения, не по последнему событию | test_source_edit_events_history_scope_and_unknown_edit_time |
| Доступность | Отсутствие в выборке не удаляет; ошибка ссылки — unavailable, не deleted_confirmed; повторное появление сохраняет message_id | test_availability_not_deletion_and_reappearance |
| Транзакция | Сбой INSERT/UPDATE/COMMIT откатывает всё; соединение пригодно после ошибки | test_update_error_rollback_and_reuse |

Полная политика точности и поясов не заменяется этой краткой таблицей:
[таблицы времени](database.md#полная-таблица-времени-согласованная-политика).
Нет приоритета profile над message_header/group_continuation. Нет достраивания
секунд, даты или UTC; разные известные offset не пересчитываются для устранения
противоречий. Конфликт и более точное свидетельство — разные понятия.

## Контракт операции и связи

Публичный вход остаётся Store.observe(run_id, observation_key, MessageObservation).
Новый ключ требует running и совпадения source_system/identity_namespace/chat_id.
Идентичность сообщения включает source_message_id; регистр всех ID сохраняется.
Точный валидный retry проверяется раньше этих бизнес-проверок. Новый устаревший
observed_at вызывает StaleObservationError, не создавая даже наблюдения. Дата
публикации и времена других сообщений не участвуют в проверке.

Для существующего сообщения выбирается максимальная revision. Новое наблюдение
всегда получает собственный observations.id и recorded_at часов хранилища;
observed_at — время чтения адаптером, не время записи или публикации.
first_seen не меняется; last_seen становится observed_at и при no_change.
last_present обновляется только при present. Retry не меняет ни одну из этих меток.

Если принятый снимок изменился, effective_revision=предыдущая revision+1 и
result=updated. Версия ссылается на создавшее её наблюдение составным FK.
При no_change effective_revision прежняя: наблюдение ссылается на уже существующую
версию и не создаёт новую. Предыдущие строки версий не обновляются и не удаляются.
Несколько допустимых изменений одного наблюдения дают одну новую версию.
Изменённые только raw времени или origin того же имени остаются в payload;
даже при изменении текста они не подменяют принятые raw/origin снимка.

Изменение известного полного текста обновляет last_content_change_detected_at
временем наблюдения, не записывая вымышленное время редактирования. Достоверное
свидетельство источника обрабатывается отдельно: непустой новый event_key двигает
last_source_edit_detected_at; без edited_time или при precision=unknown не стирается
последняя известная группа source_edited_at, включая исходный raw. Это последнее
известное время, а не утверждённое время нового события: его собственный edited_time
остаётся в payload, без переноса прежнего времени в свидетельство. Если известной
группы нет, она остаётся неизвестной. Известное время нового события принимается
целиком; допустимое изменение текста и других полей обрабатывается независимо.
Точный повтор старого события даже после нового не двигает метки.
Иной raw/time того же event_key даёт source_edit_evidence_conflict, исходное принятое
свидетельство сохраняется. Без event_key — только наблюдение и source_edit_unkeyed.
Способность MAX/web получить такие свидетельства не подтверждена.

not_in_selection не меняет availability. unavailable не заменяет ранее подтверждённое
deleted_confirmed. Только явный вход deleted_confirmed со свидетельством может
зафиксировать удаление источника; локальные данные не удаляются. При present
того же устойчивого ключа сообщение снова доступно, история недоступности сохраняется.

Ошибки формы, области, статуса, ключа, давности и SQL не считаются успешной записью.
StorageBusyError/StorageError и timeout сохраняют контракт предыдущего этапа.
Последующим этапом добавлены [get_message/list_versions/list_run_observations](read-api.md).

## Последовательность updated, no_change, retry и отката

```mermaid
sequenceDiagram
    participant C as Вызывающий модуль
    participant S as Store
    participant D as SQLite
    C->>S: observe(run_id, observation_key, observation)
    S->>D: BEGIN IMMEDIATE; поиск повтора
    alt Точный retry
        D-->>S: Исходные result, revision и conflicts
        S->>D: COMMIT без записей
    else Другой вход с тем же ключом
        S->>D: ROLLBACK
        S-->>C: IdempotencyConflictError
    else Новый ключ существующего сообщения
        S->>D: Проверки запуска, области, давности; текущая версия и история событий
        S->>S: Независимые решения по полям и единый снимок
        alt updated
            S->>D: INSERT observation с новой revision
            S->>D: INSERT новой неизменяемой версии
        else no_change
            S->>D: INSERT observation с действующей revision
        end
        S->>D: UPDATE last_seen и при present last_present
        alt Записи и deferred FK корректны
            S->>D: COMMIT
        else Ошибка SQL или COMMIT
            S->>D: ROLLBACK всех записей операции
            S-->>C: Ошибка, прежние COMMIT сохранены
        end
    end
    Note over S,C: Успешный результат возвращается только после COMMIT
```

## Проверки и ограничения

Регрессия P2: test_new_edit_preserves_last_known_time_and_original_payload проверяет
ветки None/unknown/известное время с изменением текста и без него, неизменяемость
предыдущих записей, effective_revision и точный retry после завершения запуска.
test_new_event_unknown_time_does_not_invent_initial_time проверяет отсутствие
вымышленных значений при исходно неизвестном времени.
test_stale_observation_from_other_run_is_atomic_and_retry_is_historical закрепляет
межзапусковой отказ по давности, неизменность БД, исторический retry и последующую запись.

Команды, среда и результаты — [testing.md](testing.md#этап-объединения-наблюдений).
Синтетические данные не доказывают полноту периода, истинность сигнала удаления
или редактирования, соответствие ID browser/bot и работоспособность MAX.
Для прототипа поиск event_key читает историю сообщения: стоимость линейна числу
его наблюдений. История не ограничивается и не усекается автоматически; оптимизация
без изменения семантики возможна отдельно.

До реального сбора остаются Issue #7 и безопасное восстановление журналов SQLite.
Открытие БД не восстанавливает running и не удаляет журналы. Аварийное завершение
процесса и физические ошибки диска не проверены. Windows Server 2019/2022 не проверены.
Ручное разрешение конфликтов, расписание, Playwright/MAX, GUI, бизнес-парсинг и
отчёты не реализованы. SQL-редактирование версий внешним кодом не поддерживается.
