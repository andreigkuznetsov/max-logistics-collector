# WSM.project. Рассчитать категории карточек

WSM.project    Сборщик MAX 0.2.0, сборка 2026.12.06.5

## Таблица изменений

| Дата | Автор | Основание | Содержание |
| --- | --- | --- | --- |
| 06.12.2026 | Проектная документация сборщика | Сборка 2026.12.06.5 | Первичное описание фактического поведения. |

## Описание

| Поле | Значение |
| --- | --- |
| Наименование логическое | Рассчитать категории карточек |
| Наименование физическое | `flight_corrections.project(messages, codes, decisions, *, ui_offset=None, directory=None)` |
| Назначение | Локальный метод Python. HTTP-маршрут и Swagger не предусмотрены. |
| Потребители | [UC-01](../../BA/UC.MLC.01_RefreshMessages.md), [UC-02](../../BA/UC.MLC.02_ReviewFlight.md), [UC-04](../../BA/UC.MLC.04_ExportExcel.md). Окно, счётчики обновления и подготовка Excel. |

## Параметры входные

| Параметр | Тип | Обяз. / по умолчанию | Описание и пример |
| --- | --- | --- | --- |
| messages | последовательность MessageRecord | Да | Карточки с текущими версиями. |
| codes | набор кодов \| None | Да | Коды справочника, если доступны. |
| decisions | словарь | Да | История и активные состояния ручных решений. |
| ui_offset / directory | смещение / снимок структуры | None / None | Подтверждённый часовой контекст и историческая принадлежность. |

## Параметры выходные

| Параметр | Тип | Наличие | Описание |
| --- | --- | --- | --- |
| SavedFlights | dataclass | Да | accepted, clarification, excluded, not_included и причины невключения. |

## Алгоритм

| Шаг | Действие |
| --- | --- |
| 1 | Получить кандидатов из разрешённого текста и проверить формат, дату и терминалы. В рабочей сборке допускается отдельно подтверждённая подпись подходящей пересылки. |
| 2 | Применить ручные решения к полному ключу. При смене основания проверить совместимость версии. Устаревшее или недействительное решение отражается в уточнении. |
| 3 | Для принятых записей определить историческую принадлежность на дату рейса, если сведения доступны. |
| 4 | Вернуть согласованное разбиение. Одинаковый номер у двух независимых карточек не объединяет их. |

## Коды ошибок и особые исходы

| Код или исход | Значение |
| --- | --- |
| no_candidate | Сообщение без допустимого кандидата автоматически не включается. |
| decision_stale / decision_invalid | Решение требует внимания, запись выводится на уточнение. |

## Примечания

Это вычисляемая проекция. Источник фактов и решений остаётся в [FUNC.saved_flight_snapshot](../FUNC/FUNC.saved_flight_snapshot.md). Даты и справочник проверяются также при ручном вводе.

## Ссылки на связанные материалы

- [src/max_logistics_collector/flight_corrections.py](https://github.com/andreigkuznetsov/max-logistics-collector/blob/1844b2848314cfb0c6f8530f55b8560dc8a1c63e/src/max_logistics_collector/flight_corrections.py)
- [src/max_logistics_collector/saved_flights.py](https://github.com/andreigkuznetsov/max-logistics-collector/blob/1844b2848314cfb0c6f8530f55b8560dc8a1c63e/src/max_logistics_collector/saved_flights.py)
- [src/max_logistics_collector/flight_candidates.py](https://github.com/andreigkuznetsov/max-logistics-collector/blob/2f7a99f0c95b26deea30e7c97c6b9241f46846d4/src/max_logistics_collector/flight_candidates.py)
- [tests/test_saved_flights.py](https://github.com/andreigkuznetsov/max-logistics-collector/blob/1844b2848314cfb0c6f8530f55b8560dc8a1c63e/tests/test_saved_flights.py)
- [tests/test_flight_state_system.py](https://github.com/andreigkuznetsov/max-logistics-collector/blob/2f7a99f0c95b26deea30e7c97c6b9241f46846d4/tests/test_flight_state_system.py)

Основания версии и границы проверки приведены в навигаторе пакета.
