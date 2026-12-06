# WSM.prepare_export. Подготовить книгу Excel

WSM.prepare_export    Сборщик MAX 0.2.0, сборка 2026.12.06.5

## Таблица изменений

| Дата | Автор | Основание | Содержание |
| --- | --- | --- | --- |
| 06.12.2026 | Проектная документация сборщика | Сборка 2026.12.06.5 | Первичное описание фактического поведения. |

## Описание

| Поле | Значение |
| --- | --- |
| Наименование логическое | Подготовить книгу Excel |
| Наименование физическое | `offline_excel.prepare_export(snapshot, *, ui_offset=None, generated_at=None, period=None)` |
| Назначение | Локальный метод Python. HTTP-маршрут и Swagger не предусмотрены. |
| Потребители | [UC-04](../../BA/UC.MLC.04_ExportExcel.md). Команда выгрузки Excel. |

## Параметры входные

| Параметр | Тип | Обяз. / по умолчанию | Описание и пример |
| --- | --- | --- | --- |
| snapshot | FlightSnapshot | Да | Единый снимок сохранённого набора. |
| ui_offset | str \| None | None | Подтверждённое смещение времени интерфейса. |
| generated_at | datetime \| None | Текущий UTC | Время формирования с TZ. |
| period | пара date \| None | Весь набор | Границы по дате рейса включительно. |

## Параметры выходные

| Параметр | Тип | Наличие | Описание |
| --- | --- | --- | --- |
| ExportBook | dataclass | Да | Проекция, листы, время формирования и сводки. |

## Алгоритм

| Шаг | Действие |
| --- | --- |
| 1 | Рассчитать категории из снимка через общую проекцию. Проверить, что категории покрывают сохранённый набор. |
| 2 | Отфильтровать принятые записи и сводки по дате рейса. Уточнения и исключения оставить по всему набору. |
| 3 | Сформировать листы и метаданные. Публикацию книги выполняет отдельный write_export с проверкой состояния файла назначения. |

## Коды ошибок и особые исходы

| Код или исход | Значение |
| --- | --- |
| ExportError | Невалидный период, часовой контекст или несогласованные счётчики. |
| Конфликт файла при записи | write_export отклоняет подмену или неподтверждённую перезапись. |

## Примечания

Метод подготовки не читает MAX и не записывает файл. Время формирования и выбранный период не доказывают полноту чата.

## Ссылки на связанные материалы

- [src/max_logistics_collector/offline_excel.py](https://github.com/andreigkuznetsov/max-logistics-collector/blob/2f7a99f0c95b26deea30e7c97c6b9241f46846d4/src/max_logistics_collector/offline_excel.py)
- [src/max_logistics_collector/departure_summary.py](https://github.com/andreigkuznetsov/max-logistics-collector/blob/2f7a99f0c95b26deea30e7c97c6b9241f46846d4/src/max_logistics_collector/departure_summary.py)
- [docs/monthly-summaries.md](https://github.com/andreigkuznetsov/max-logistics-collector/blob/2f7a99f0c95b26deea30e7c97c6b9241f46846d4/docs/monthly-summaries.md)
- [tests/test_offline_excel.py](https://github.com/andreigkuznetsov/max-logistics-collector/blob/2f7a99f0c95b26deea30e7c97c6b9241f46846d4/tests/test_offline_excel.py)

Основания версии и границы проверки приведены в навигаторе пакета.
