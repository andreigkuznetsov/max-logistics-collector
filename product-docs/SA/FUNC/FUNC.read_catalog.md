# FUNC.read_catalog. Прочитать и проверить каталог резервов

FUNC.read_catalog    Сборщик MAX 0.2.0, сборка 2026.12.06.5

## Таблица изменений

| Дата | Автор | Основание | Содержание |
| --- | --- | --- | --- |
| 06.12.2026 | Проектная документация сборщика | Сборка 2026.12.06.5 | Первичное описание фактического поведения. |

## Описание

| Поле | Значение |
| --- | --- |
| Наименование логическое | Прочитать и проверить каталог резервов |
| Наименование физическое | `backup_catalog.read_catalog(view, *, timeout=30.0)` |
| Назначение | Операция слоя хранения Python/SQLite. |
| Прямая инициация | Управляемый Store и координатор резервов из [UC-01](../../BA/UC.MLC.01_RefreshMessages.md) и [UC-05](../../BA/UC.MLC.05_TransferHistory.md). |

## Параметры входные

| Параметр | Тип | Обяз. / по умолчанию | Описание и пример |
| --- | --- | --- | --- |
| view | открытый managed Store | Да | Контекст рабочего хранилища и его блокировки. |
| timeout | число секунд | 30,0 в доступном базовом API | Рабочий сценарий повторного допуска перед чтением .5 использует 120 с. |

## Параметры выходные

| Параметр | Тип | Наличие | Описание |
| --- | --- | --- | --- |
| индекс каталога | данные каталога | При успехе | Связи latest и previous в рамках проверенного хранилища. |

## Описание логики выполнения

| Шаг | Действие |
| --- | --- |
| 1 | Под защитой хранилища прочитать указатель каталога. |
| 2 | Проверить принадлежность и целостность копий по манифестам. Не выбирать копию по имени папки или времени изменения. |
| 3 | Вернуть каталог, если текущие ссылки и проверка согласованы. |

## Ошибки и атомарность

| Код или исход | Значение |
| --- | --- |
| CatalogError или ошибка проверки | Отсутствующие данные, нарушение манифеста, повреждение или отказ проверки. |

## Примечания

Чтение каталога не создаёт новый резерв. Публикация копий и переключение активной истории имеют отдельные контракты.

## Ссылки на связанные материалы

- [src/max_logistics_collector/backup_catalog.py](https://github.com/andreigkuznetsov/max-logistics-collector/blob/2f7a99f0c95b26deea30e7c97c6b9241f46846d4/src/max_logistics_collector/backup_catalog.py)
- [src/max_logistics_collector/managed.py](https://github.com/andreigkuznetsov/max-logistics-collector/blob/2f7a99f0c95b26deea30e7c97c6b9241f46846d4/src/max_logistics_collector/managed.py)
- [docs/backup-catalog.md](https://github.com/andreigkuznetsov/max-logistics-collector/blob/2f7a99f0c95b26deea30e7c97c6b9241f46846d4/docs/backup-catalog.md)
- [tests/test_backup_catalog.py](https://github.com/andreigkuznetsov/max-logistics-collector/blob/2f7a99f0c95b26deea30e7c97c6b9241f46846d4/tests/test_backup_catalog.py)
- [tests/test_verified_backup_pair.py](https://github.com/andreigkuznetsov/max-logistics-collector/blob/2f7a99f0c95b26deea30e7c97c6b9241f46846d4/tests/test_verified_backup_pair.py)

Основания версии и границы проверки приведены в навигаторе пакета.
