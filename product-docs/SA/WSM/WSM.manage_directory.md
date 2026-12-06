# WSM.manage_directory. Изменить справочник терминалов

WSM.manage_directory    Сборщик MAX 0.2.0, сборка 2026.12.06.5

## Таблица изменений

| Дата | Автор | Основание | Содержание |
| --- | --- | --- | --- |
| 06.12.2026 | Проектная документация сборщика | Сборка 2026.12.06.5 | Первичное описание фактического поведения. |

## Описание

| Поле | Значение |
| --- | --- |
| Наименование логическое | Изменить справочник терминалов |
| Наименование физическое | `flight_corrections.CorrectionSession.manage_directory(**values)` |
| Назначение | Локальный метод Python. HTTP-маршрут и Swagger не предусмотрены. |
| Потребители | [UC-03](../../BA/UC.MLC.03_ManageDirectory.md). Редактор справочника и структуры. |

## Параметры входные

| Параметр | Тип | Обяз. / по умолчанию | Описание и пример |
| --- | --- | --- | --- |
| values | именованные параметры | По операции редактора | Данные выбранной операции по контракту Store.manage_directory. Делегируются без изменения. |

## Параметры выходные

| Параметр | Тип | Наличие | Описание |
| --- | --- | --- | --- |
| projection, receipt | tuple | Да | Актуальная проекция рейсов и квитанция изменения справочника. |

## Алгоритм

| Шаг | Действие |
| --- | --- |
| 1 | Передать параметры открытой сессии в Store.manage_directory. |
| 2 | После успешной записи перечитать проекцию, чтобы новая структура отразилась в категориях и отчётах. |

## Коды ошибок и особые исходы

| Код или исход | Значение |
| --- | --- |
| Данные не проходят проверку | Редактор показывает отказ операции. Подтверждение принадлежности по недостоверным данным не выполняется. |

## Примечания

Добавление терминала и смена принадлежности имеют самостоятельные точки входа сессии. Подробности операций приведены в документации справочника.

## Ссылки на связанные материалы

- [src/max_logistics_collector/flight_corrections.py](https://github.com/andreigkuznetsov/max-logistics-collector/blob/1844b2848314cfb0c6f8530f55b8560dc8a1c63e/src/max_logistics_collector/flight_corrections.py)
- [src/max_logistics_collector/storage/sqlite.py](https://github.com/andreigkuznetsov/max-logistics-collector/blob/1844b2848314cfb0c6f8530f55b8560dc8a1c63e/src/max_logistics_collector/storage/sqlite.py)
- [src/max_logistics_collector/storage/directory.py](https://github.com/andreigkuznetsov/max-logistics-collector/blob/2f7a99f0c95b26deea30e7c97c6b9241f46846d4/src/max_logistics_collector/storage/directory.py)
- [docs/directory-editor.md](https://github.com/andreigkuznetsov/max-logistics-collector/blob/2f7a99f0c95b26deea30e7c97c6b9241f46846d4/docs/directory-editor.md)
- [tests/test_directory_editor_system.py](https://github.com/andreigkuznetsov/max-logistics-collector/blob/2f7a99f0c95b26deea30e7c97c6b9241f46846d4/tests/test_directory_editor_system.py)

Основания версии и границы проверки приведены в навигаторе пакета.
