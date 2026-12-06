# WSM.prepare_with_history. Подготовить сетевой источник MAX

WSM.prepare_with_history    Сборщик MAX 0.2.0, сборка 2026.12.06.5

## Таблица изменений

| Дата | Автор | Основание | Содержание |
| --- | --- | --- | --- |
| 06.12.2026 | Проектная документация сборщика | Сборка 2026.12.06.5 | Первичное описание фактического поведения. |

## Описание

| Поле | Значение |
| --- | --- |
| Наименование логическое | Подготовить сетевой источник MAX |
| Наименование физическое | `network_read.source.NetworkSource.prepare_with_history(period, cancel, progress, get_message, *, storage_identity)` |
| Назначение | Локальный метод Python. HTTP-маршрут и Swagger не предусмотрены. |
| Потребители | [WSM.execute](WSM.execute.md), режим max_network. |

## Параметры входные

| Параметр | Тип | Обяз. / по умолчанию | Описание и пример |
| --- | --- | --- | --- |
| period | объект периода | Да | Период сообщений. |
| cancel / progress | событие / callback | Да | Сигнал отмены и обработчик прогресса. |
| get_message | callback | Да | Чтение сохранённой карточки по полному ключу. |
| storage_identity | идентичность хранилища | Да | Связь сетевых метаданных с конкретным экземпляром SQLite. |

## Параметры выходные

| Параметр | Тип | Наличие | Описание |
| --- | --- | --- | --- |
| поток пакетов | итератор Batch | При допуске | Наблюдения, пригодные для обработки в рабочем чате, и диагностические признаки. |

## Алгоритм

| Шаг | Действие |
| --- | --- |
| 1 | Открыть настроенный браузерный профиль под блокировкой. Проверить профиль, область чата и часовой контекст. |
| 2 | Запустить Chromium через chromium.launch_persistent_context. В .5 лимит вызова равен 120 с, внешний watchdog равен 125 с. Переход на страницу ограничен 14 с. |
| 3 | Принять данные только после проверки происхождения страницы и сетевого потока, целевого чата, пары запрос–ответ и согласованности записей. |
| 4 | Сопоставить записи с сохранённой историей. Не передавать спорные идентификаторы в запись. Для подходящей пересылки передать подпись отдельным полем по правилам #207. |

## Коды ошибок и особые исходы

| Код или исход | Значение |
| --- | --- |
| browser_launch | Отказ запуска или превышение бюджета запуска. |
| Отказ проверки происхождения | Затронутая попытка не передаёт порции в SQLite. |
| Спорный ID | Исключается из обработки. Покрытие остаётся неподтверждённым. |

## Примечания

Путь запуска независим от DOM-режима. Установление верхней границы и полнота охвата проверяются отдельно. Внешний протокол MAX принадлежит MAX.

## Ссылки на связанные материалы

- [src/max_logistics_collector/network_read/source.py](https://github.com/andreigkuznetsov/max-logistics-collector/blob/2f7a99f0c95b26deea30e7c97c6b9241f46846d4/src/max_logistics_collector/network_read/source.py)
- [src/max_logistics_collector/network_read/observer.py](https://github.com/andreigkuznetsov/max-logistics-collector/blob/2f7a99f0c95b26deea30e7c97c6b9241f46846d4/src/max_logistics_collector/network_read/observer.py)
- [docs/network-candidate.md](https://github.com/andreigkuznetsov/max-logistics-collector/blob/2f7a99f0c95b26deea30e7c97c6b9241f46846d4/docs/network-candidate.md)
- [tests/test_network_refresh.py](https://github.com/andreigkuznetsov/max-logistics-collector/blob/2f7a99f0c95b26deea30e7c97c6b9241f46846d4/tests/test_network_refresh.py)

Основания версии и границы проверки приведены в навигаторе пакета.
