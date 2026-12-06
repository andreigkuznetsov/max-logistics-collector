# FUNC.observe. Сохранить наблюдение карточки

FUNC.observe    Сборщик MAX 0.2.0, сборка 2026.12.06.5

## Таблица изменений

| Дата | Автор | Основание | Содержание |
| --- | --- | --- | --- |
| 06.12.2026 | Проектная документация сборщика | Сборка 2026.12.06.5 | Первичное описание фактического поведения. |

## Описание

| Поле | Значение |
| --- | --- |
| Наименование логическое | Сохранить наблюдение карточки |
| Наименование физическое | `storage.sqlite.Store.observe(run_id, observation_key, observation)` |
| Назначение | Операция слоя хранения Python/SQLite. |
| Прямая инициация | [WSM.execute](../WSM/WSM.execute.md) через сессию сбора. Запуск по расписанию внутри функции отсутствует. |

## Параметры входные

| Параметр | Тип | Обяз. / по умолчанию | Описание и пример |
| --- | --- | --- | --- |
| run_id | int | Да | ID запущенной операции в SQLite. Пример: 25. |
| observation_key | str | Да | Устойчивый ключ операции наблюдения внутри запуска. |
| observation | MessageObservation | Да | Полный ключ сообщения, время наблюдения, доказанные поля текста, автора и времени сообщения. |

## Параметры выходные

| Параметр | Тип | Наличие | Описание |
| --- | --- | --- | --- |
| ObservationResult | dataclass | Да | message_id, observation_id, результат, effective_revision, сведения о конфликтах. |

## Описание логики выполнения

| Шаг | Действие |
| --- | --- |
| 1 | Проверить входную модель, область запуска и возможность записи. |
| 2 | В одной транзакции проверить ключ наблюдения. Для точного повтора с тем же временем, полным ключом и содержимым вернуть прежний результат, изменённый вход отклонить. |
| 3 | По полному ключу вставить или сопоставить карточку, применить правила версий и сохранить наблюдение. |
| 4 | Вернуть inserted, updated или no_change. no_change означает, что наблюдение не потребовало новой версии карточки. Категория отчёта вычисляется отдельно. |

## Ошибки и атомарность

| Код или исход | Значение |
| --- | --- |
| IdempotencyConflictError | Повтор с тем же ключом наблюдения и другим входом. |
| ValidationError | Неподдерживаемая модель или некорректные поля. |

## Примечания

Область и ключ сообщения обязательны. В рабочей сборке отдельно хранится допустимая подпись пересылки. Номера рейсов не используются в качестве ключей SQLite.

## Ссылки на связанные материалы

- [src/max_logistics_collector/storage/sqlite.py](https://github.com/andreigkuznetsov/max-logistics-collector/blob/1844b2848314cfb0c6f8530f55b8560dc8a1c63e/src/max_logistics_collector/storage/sqlite.py)
- [src/max_logistics_collector/storage/observations.py](https://github.com/andreigkuznetsov/max-logistics-collector/blob/1844b2848314cfb0c6f8530f55b8560dc8a1c63e/src/max_logistics_collector/storage/observations.py)
- [docs/first-observation.md](https://github.com/andreigkuznetsov/max-logistics-collector/blob/2f7a99f0c95b26deea30e7c97c6b9241f46846d4/docs/first-observation.md)
- [docs/merge-observations.md](https://github.com/andreigkuznetsov/max-logistics-collector/blob/2f7a99f0c95b26deea30e7c97c6b9241f46846d4/docs/merge-observations.md)

Основания версии и границы проверки приведены в навигаторе пакета.
