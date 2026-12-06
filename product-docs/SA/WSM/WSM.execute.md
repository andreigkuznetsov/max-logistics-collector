# WSM.execute. Выполнить обновление сообщений

WSM.execute    Сборщик MAX 0.2.0, сборка 2026.12.06.5

## Таблица изменений

| Дата | Автор | Основание | Содержание |
| --- | --- | --- | --- |
| 06.12.2026 | Проектная документация сборщика | Сборка 2026.12.06.5 | Первичное описание фактического поведения. |

## Описание

| Поле | Значение |
| --- | --- |
| Наименование логическое | Выполнить обновление сообщений |
| Наименование физическое | `message_refresh.execute(workspace, source, period, *, mode, cancel, progress, ui_offset)` |
| Назначение | Локальный метод Python. HTTP-маршрут и Swagger не предусмотрены. |
| Потребители | [UC-01](../../BA/UC.MLC.01_RefreshMessages.md). Штатный диалог обновления через фоновую задачу. |

## Параметры входные

| Параметр | Тип | Обяз. / по умолчанию | Описание и пример |
| --- | --- | --- | --- |
| workspace | путь | Да | Рабочая область зарегистрированной истории. |
| source | объект источника | Да | Настроенный источник, в рабочем сценарии max_network. |
| period | объект периода | Да | Запрошенные границы и часовой контекст. |
| mode | str | selected | Режим обхода выбранного периода. |
| cancel / progress | событие / callback | None / без действия | Отмена и уведомления о ходе. |
| ui_offset | str | +03:00 | Смещение для классификации и диагностики. |

## Параметры выходные

| Параметр | Тип | Наличие | Описание |
| --- | --- | --- | --- |
| RefreshResult | dataclass | Да | Статус, запрошенный интервал, счётчики, категории и, если сформированы, run_id, сведения об ошибке и резерве. |
| technical_journal_saved | bool \| None | Поле результата | Исход фоновой записи журнала. Отдельно от результата чтения. |

## Алгоритм

| Шаг | Действие |
| --- | --- |
| 1 | Получить блокировку рабочей истории и проверить согласованную пару резервов. В сборке 2026.12.06.5 повторная проверка получает 120 с. |
| 2 | Подготовить источник. Для max_network отказ запуска Chromium прерывает операцию до предварительного снимка и записи запуска. |
| 3 | Создать предварительный снимок перед записью наблюдений. Для этого этапа выделено 120 с. |
| 4 | Выполнить запись наблюдений по полным ключам и получить категории из сохранённого состояния. Завершить запуск и обработать итоговый резерв. |
| 5 | После вычисления результата попытаться записать технический журнал через [WSM.append_bounded](WSM.append_bounded.md). |

## Коды ошибок и особые исходы

| Код или исход | Значение |
| --- | --- |
| Отказ проверки резервов | До первого вызова источника. |
| Ошибка запуска | Этап browser_launch. Запуск SQLite ещё не записан. |
| Отмена или неполное чтение | Уже записанные данные сохраняются. Счётчики не доказывают полноту периода. |
| Ошибка журнала | Результат сбора остаётся в SQLite. |

## Примечания

Технические сведения о порядке запуска и лимитах 2026.12.06.5 сверены с отчётом сборки. Применительно к режиму чтения сетевого MAX см. [WSM.prepare_with_history](WSM.prepare_with_history.md).

## Ссылки на связанные материалы

- [src/max_logistics_collector/message_refresh.py](https://github.com/andreigkuznetsov/max-logistics-collector/blob/2f7a99f0c95b26deea30e7c97c6b9241f46846d4/src/max_logistics_collector/message_refresh.py)
- [src/max_logistics_collector/refresh_dialog.py](https://github.com/andreigkuznetsov/max-logistics-collector/blob/2f7a99f0c95b26deea30e7c97c6b9241f46846d4/src/max_logistics_collector/refresh_dialog.py)
- [src/max_logistics_collector/collection_workflow.py](https://github.com/andreigkuznetsov/max-logistics-collector/blob/2f7a99f0c95b26deea30e7c97c6b9241f46846d4/src/max_logistics_collector/collection_workflow.py)
- [tests/test_message_refresh.py](https://github.com/andreigkuznetsov/max-logistics-collector/blob/2f7a99f0c95b26deea30e7c97c6b9241f46846d4/tests/test_message_refresh.py)
- [tests/test_network_refresh.py](https://github.com/andreigkuznetsov/max-logistics-collector/blob/2f7a99f0c95b26deea30e7c97c6b9241f46846d4/tests/test_network_refresh.py)

Основания версии и границы проверки приведены в навигаторе пакета.
