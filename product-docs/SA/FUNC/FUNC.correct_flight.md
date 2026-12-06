# FUNC.correct_flight. Записать ручное исправление номера

FUNC.correct_flight    Сборщик MAX 0.2.0, сборка 2026.12.06.5

## Таблица изменений

| Дата | Автор | Основание | Содержание |
| --- | --- | --- | --- |
| 06.12.2026 | Проектная документация сборщика | Сборка 2026.12.06.5 | Первичное описание фактического поведения. |

## Описание

| Поле | Значение |
| --- | --- |
| Наименование логическое | Записать ручное исправление номера |
| Наименование физическое | `storage.sqlite.Store.correct_flight(key, number, *, reason, operation_key, source_revision, expected_decision, ui_offset=None, actor=local-user)` |
| Назначение | Операция слоя хранения Python/SQLite. |
| Прямая инициация | [WSM.apply](../WSM/WSM.apply.md), действие оператора. |

## Параметры входные

| Параметр | Тип | Обяз. / по умолчанию | Описание и пример |
| --- | --- | --- | --- |
| key | MessageKey | Да | Полный ключ карточки: система, namespace, чат и ID сообщения. |
| number | str | Да | Канонический номер рейса. Пример: 0412MOIROV7. |
| reason | str | Да | Причина ручного действия. |
| operation_key | str | Да | Ключ идемпотентности команды. |
| source_revision | int | Да | Ожидаемая ревизия основания решения. |
| expected_decision | состояние \| None | Да | Решение, которое UI видел перед командой. |
| ui_offset / actor | str \| None / str | None / local-user | Часовой контекст и автор решения. |

## Параметры выходные

| Параметр | Тип | Наличие | Описание |
| --- | --- | --- | --- |
| result | квитанция решения | Да | Сохранённое событие ручной правки либо результат точного повтора. |

## Описание логики выполнения

| Шаг | Действие |
| --- | --- |
| 1 | Начать транзакцию. Проверить версию карточки, ожидаемое решение, причину и повтор операции. |
| 2 | Проверить доступность исправления и корректность номера, даты и справочника. |
| 3 | Добавить событие в журнал решений и обновить активное состояние для выбранной карточки. |

## Ошибки и атомарность

| Код или исход | Значение |
| --- | --- |
| DecisionError | Неверная причина, кандидат не подходит, решение или версия устарели либо номер не проходит проверку. |

## Примечания

Операция не переписывает исходный текст. Отмена выполняется отдельным вызовом undo_flight_correction.

## Ссылки на связанные материалы

- [src/max_logistics_collector/storage/sqlite.py](https://github.com/andreigkuznetsov/max-logistics-collector/blob/1844b2848314cfb0c6f8530f55b8560dc8a1c63e/src/max_logistics_collector/storage/sqlite.py)
- [src/max_logistics_collector/storage/flight_decisions.py](https://github.com/andreigkuznetsov/max-logistics-collector/blob/1844b2848314cfb0c6f8530f55b8560dc8a1c63e/src/max_logistics_collector/storage/flight_decisions.py)
- [docs/flight-corrections.md](https://github.com/andreigkuznetsov/max-logistics-collector/blob/2f7a99f0c95b26deea30e7c97c6b9241f46846d4/docs/flight-corrections.md)
- [tests/test_flight_corrections.py](https://github.com/andreigkuznetsov/max-logistics-collector/blob/1844b2848314cfb0c6f8530f55b8560dc8a1c63e/tests/test_flight_corrections.py)

Основания версии и границы проверки приведены в навигаторе пакета.
