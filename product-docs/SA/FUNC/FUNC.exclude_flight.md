# FUNC.exclude_flight. Исключить карточку из статистики

FUNC.exclude_flight    Сборщик MAX 0.2.0, сборка 2026.12.06.5

## Таблица изменений

| Дата | Автор | Основание | Содержание |
| --- | --- | --- | --- |
| 06.12.2026 | Проектная документация сборщика | Сборка 2026.12.06.5 | Первичное описание фактического поведения. |

## Описание

| Поле | Значение |
| --- | --- |
| Наименование логическое | Исключить карточку из статистики |
| Наименование физическое | `storage.sqlite.Store.exclude_flight(key, *, reason, operation_key, source_revision, expected_decision, ui_offset=None, actor=local-user)` |
| Назначение | Операция слоя хранения Python/SQLite. |
| Прямая инициация | [UC-02](../../BA/UC.MLC.02_ReviewFlight.md) через CorrectionSession.exclude. |

## Параметры входные

| Параметр | Тип | Обяз. / по умолчанию | Описание и пример |
| --- | --- | --- | --- |
| key | MessageKey | Да | Полный ключ карточки: система, namespace, чат и ID сообщения. |
| reason | str | Да | Причина ручного действия. |
| operation_key | str | Да | Ключ идемпотентности команды. |
| source_revision | int | Да | Ожидаемая ревизия основания решения. |
| expected_decision | состояние \| None | Да | Решение, которое UI видел перед командой. |
| ui_offset / actor | str \| None / str | None / local-user | Часовой контекст и автор решения. |

## Параметры выходные

| Параметр | Тип | Наличие | Описание |
| --- | --- | --- | --- |
| result | квитанция решения | Да | Активное исключение выбранной карточки либо исходная квитанция точного повтора. |

## Описание логики выполнения

| Шаг | Действие |
| --- | --- |
| 1 | Начать транзакцию и проверить поддержку ручных исключений. |
| 2 | Проверить версию, полное совпадение повтора, причину и право исключить карточку по её состоянию. |
| 3 | Добавить событие exclude. Сохранить исходное сообщение и прежнюю историю решений. |

## Ошибки и атомарность

| Код или исход | Значение |
| --- | --- |
| DecisionError | Неподдерживаемое хранилище, отсутствует подходящий кандидат или конфликт версии и активного решения. |

## Примечания

Другой полный ключ, включая оригинал пересылки, не затрагивается. Отмена выполняется отдельным вызовом undo_flight_exclusion.

## Ссылки на связанные материалы

- [src/max_logistics_collector/storage/sqlite.py](https://github.com/andreigkuznetsov/max-logistics-collector/blob/1844b2848314cfb0c6f8530f55b8560dc8a1c63e/src/max_logistics_collector/storage/sqlite.py)
- [src/max_logistics_collector/storage/flight_decisions.py](https://github.com/andreigkuznetsov/max-logistics-collector/blob/1844b2848314cfb0c6f8530f55b8560dc8a1c63e/src/max_logistics_collector/storage/flight_decisions.py)
- [docs/manual-exclusions.md](https://github.com/andreigkuznetsov/max-logistics-collector/blob/2f7a99f0c95b26deea30e7c97c6b9241f46846d4/docs/manual-exclusions.md)
- [tests/test_flight_exclusions.py](https://github.com/andreigkuznetsov/max-logistics-collector/blob/2f7a99f0c95b26deea30e7c97c6b9241f46846d4/tests/test_flight_exclusions.py)

Основания версии и границы проверки приведены в навигаторе пакета.
