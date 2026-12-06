# UC.MLC. Выгрузить отчёт Excel

UC.MLC.04    Сборщик MAX 0.2.0, сборка 2026.12.06.5

## Таблица изменений

| Дата | Автор | Основание | Содержание |
| --- | --- | --- | --- |
| 06.12.2026 | Проектная документация сборщика | Сборка 2026.12.06.5 | Первичное описание фактического поведения. |

## Вариант использования

| Поле | Значение |
| --- | --- |
| ID | UC.MLC.04 |
| Наименование | Выгрузить отчёт Excel |
| Статус | Описание версии 2026.12.06.5 |
| Связанная история | [US.MLC.04](US.MLC.04_ExportExcel.md) |
| Система | Сборщик MAX |
| Действующее лицо | Оператор или аналитик |
| Цель | Анализировать статистику с учётом подтверждённых ручных решений. |
| Краткое описание | Выгружать реестр и сводки за выбранный период. |
| Предварительные условия | Открыта сохранённая история. Доступна папка назначения. |
| Условие инициации | Оператор нажимает «Выгрузить Excel». |

## Основной сценарий

| Шаг | Действие и результат |
| --- | --- |
| 1 | Оператор выбирает период по дате рейса или выгрузку всего сохранённого набора и указывает файл XLSX. |
| 2 | Сборщик получает согласованный снимок хранилища и пересчитывает категории по тем же правилам, что и в окне. |
| 3 | Сборщик строит реестр, листы уточнений и исключений, сведения о выгрузке и сводки. |
| 4 | Программа сохраняет книгу и сообщает результат. Фильтр поиска и текущая вкладка не ограничивают выгрузку. |

## Альтернативные сценарии

| Ветка | Условие и результат |
| --- | --- |
| АС-01 к шагам 1 и 4 | Файл уже есть. Требуется подтверждение перезаписи. Если файл изменился во время выгрузки, исходный файл сохраняется. |
| АС-02 к шагу 3 | Период ограничивает принятые записи и сводки. Уточнения и ручные исключения выгружаются по всему сохранённому набору. |
| АС-03 к шагу 4 | При ошибке записи или недоступном пути Сборщик сообщает об отказе. Результат чтения в MAX при этом не меняется. |

## Результат и критерии приёмки

- Excel использует сохранённые данные и не инициирует чтение чата.
- Каждое принятое сообщение даёт отдельную строку. Исключённые карточки не увеличивают число нарушений.
- Метаданные отчёта позволяют отличить весь сохранённый набор от принятых записей за выбранный период.

R02–R03, R06, R18–R19. [WSM.prepare_export](../SA/WSM/WSM.prepare_export.md), [WSM.project](../SA/WSM/WSM.project.md), [FUNC.saved_flight_snapshot](../SA/FUNC/FUNC.saved_flight_snapshot.md).

## Ссылки на связанные материалы

- [docs/offline-excel.md](https://github.com/andreigkuznetsov/max-logistics-collector/blob/2f7a99f0c95b26deea30e7c97c6b9241f46846d4/docs/offline-excel.md)
- [docs/departure-summary.md](https://github.com/andreigkuznetsov/max-logistics-collector/blob/2f7a99f0c95b26deea30e7c97c6b9241f46846d4/docs/departure-summary.md)
- [docs/monthly-summaries.md](https://github.com/andreigkuznetsov/max-logistics-collector/blob/2f7a99f0c95b26deea30e7c97c6b9241f46846d4/docs/monthly-summaries.md)
- [src/max_logistics_collector/offline_excel.py](https://github.com/andreigkuznetsov/max-logistics-collector/blob/2f7a99f0c95b26deea30e7c97c6b9241f46846d4/src/max_logistics_collector/offline_excel.py)
- [tests/test_offline_excel.py](https://github.com/andreigkuznetsov/max-logistics-collector/blob/2f7a99f0c95b26deea30e7c97c6b9241f46846d4/tests/test_offline_excel.py)
- [tests/test_statistics_exclusions_excel.py](https://github.com/andreigkuznetsov/max-logistics-collector/blob/2f7a99f0c95b26deea30e7c97c6b9241f46846d4/tests/test_statistics_exclusions_excel.py)

Основания версии и границы проверки приведены в навигаторе пакета.
