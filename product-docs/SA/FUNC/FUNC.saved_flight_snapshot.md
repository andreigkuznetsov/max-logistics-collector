# FUNC.saved_flight_snapshot. Прочитать единый снимок реестра

FUNC.saved_flight_snapshot    Сборщик MAX 0.2.0, сборка 2026.12.06.5

## Таблица изменений

| Дата | Автор | Основание | Содержание |
| --- | --- | --- | --- |
| 06.12.2026 | Проектная документация сборщика | Сборка 2026.12.06.5 | Первичное описание фактического поведения. |

## Описание

| Поле | Значение |
| --- | --- |
| Наименование логическое | Прочитать единый снимок реестра |
| Наименование физическое | `storage.sqlite.Store.saved_flight_snapshot()` |
| Назначение | Операция слоя хранения Python/SQLite. |
| Прямая инициация | [WSM.project](../WSM/WSM.project.md), [WSM.prepare_export](../WSM/WSM.prepare_export.md), сверка категорий при обновлении. |

## Параметры входные

Входные параметры отсутствуют. Используется контекст открытого Store.

## Параметры выходные

| Параметр | Тип | Наличие | Описание |
| --- | --- | --- | --- |
| FlightSnapshot | dataclass | Да | Сообщения с текущими версиями, коды терминалов, варианты ручных решений, структура и запуски. |

## Описание логики выполнения

| Шаг | Действие |
| --- | --- |
| 1 | Открыть согласованное чтение под защитой Store. |
| 2 | Получить текущую ревизию каждой карточки и доступную историю ручного авторства. |
| 3 | Проверить согласованность справочника и получить решения, структуру и запуски. |
| 4 | Вернуть единый снимок. Классификацию выполняет прикладной слой. |

## Ошибки и атомарность

| Код или исход | Значение |
| --- | --- |
| StorageError | Нарушена структура рабочего набора, например отсутствует текущая версия. |

## Примечания

Функция не меняет схему, хранилище или данные MAX. Свежесть чтения и полнота истории различаются.

## Ссылки на связанные материалы

- [src/max_logistics_collector/storage/sqlite.py](https://github.com/andreigkuznetsov/max-logistics-collector/blob/1844b2848314cfb0c6f8530f55b8560dc8a1c63e/src/max_logistics_collector/storage/sqlite.py)
- [src/max_logistics_collector/storage/records.py](https://github.com/andreigkuznetsov/max-logistics-collector/blob/2f7a99f0c95b26deea30e7c97c6b9241f46846d4/src/max_logistics_collector/storage/records.py)
- [tests/test_saved_flights.py](https://github.com/andreigkuznetsov/max-logistics-collector/blob/1844b2848314cfb0c6f8530f55b8560dc8a1c63e/tests/test_saved_flights.py)
- [tests/test_offline_excel_state.py](https://github.com/andreigkuznetsov/max-logistics-collector/blob/2f7a99f0c95b26deea30e7c97c6b9241f46846d4/tests/test_offline_excel_state.py)

Основания версии и границы проверки приведены в навигаторе пакета.
