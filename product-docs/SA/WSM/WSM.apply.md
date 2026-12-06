# WSM.apply. Применить ручное исправление

WSM.apply    Сборщик MAX 0.2.0, сборка 2026.12.06.5

## Таблица изменений

| Дата | Автор | Основание | Содержание |
| --- | --- | --- | --- |
| 06.12.2026 | Проектная документация сборщика | Сборка 2026.12.06.5 | Первичное описание фактического поведения. |

## Описание

| Поле | Значение |
| --- | --- |
| Наименование логическое | Применить ручное исправление |
| Наименование физическое | `flight_corrections.CorrectionSession.apply(entry, number, reason, operation_key)` |
| Назначение | Локальный метод Python. HTTP-маршрут и Swagger не предусмотрены. |
| Потребители | [UC-02](../../BA/UC.MLC.02_ReviewFlight.md). Диалог «Исправить номер рейса». |

## Параметры входные

| Параметр | Тип | Обяз. / по умолчанию | Описание и пример |
| --- | --- | --- | --- |
| entry | запись проекции | Да | Выбранная карточка с ключом, версией и состоянием решения. |
| number | str | Да | Подтверждённый номер. Пример: 0412MOIROV7. |
| reason | str | Да | Причина ручной правки. |
| operation_key | str | Да | Идентификатор команды для точного повтора. |

## Параметры выходные

| Параметр | Тип | Наличие | Описание |
| --- | --- | --- | --- |
| projection, result | tuple | Да | Новые вкладки и квитанция функции БД. |

## Алгоритм

| Шаг | Действие |
| --- | --- |
| 1 | Взять полный ключ выбранной карточки, ожидаемую версию текста и активное решение. |
| 2 | Вызвать [FUNC.correct_flight](../FUNC/FUNC.correct_flight.md) с часовым контекстом текущей сессии. |
| 3 | После успешной записи перечитать проекцию. |

## Коды ошибок и особые исходы

| Код или исход | Значение |
| --- | --- |
| DecisionError | Некорректный номер, дата, справочник, причина или состояние записи. |
| Конфликт повтора | С тем же ключом нельзя применить другую команду. |

## Примечания

Исключение и отмена проходят по отдельным методам сессии. Сценарии описаны в [UC-02](../../BA/UC.MLC.02_ReviewFlight.md). Этот документ относится к apply.

## Ссылки на связанные материалы

- [src/max_logistics_collector/flight_corrections.py](https://github.com/andreigkuznetsov/max-logistics-collector/blob/1844b2848314cfb0c6f8530f55b8560dc8a1c63e/src/max_logistics_collector/flight_corrections.py)
- [src/max_logistics_collector/storage/flight_decisions.py](https://github.com/andreigkuznetsov/max-logistics-collector/blob/1844b2848314cfb0c6f8530f55b8560dc8a1c63e/src/max_logistics_collector/storage/flight_decisions.py)
- [tests/test_flight_corrections.py](https://github.com/andreigkuznetsov/max-logistics-collector/blob/1844b2848314cfb0c6f8530f55b8560dc8a1c63e/tests/test_flight_corrections.py)

Основания версии и границы проверки приведены в навигаторе пакета.
