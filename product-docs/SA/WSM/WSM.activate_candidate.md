# WSM.activate_candidate. Активировать проверенную копию

WSM.activate_candidate    Сборщик MAX 0.2.0, сборка 2026.12.06.5

## Таблица изменений

| Дата | Автор | Основание | Содержание |
| --- | --- | --- | --- |
| 06.12.2026 | Проектная документация сборщика | Сборка 2026.12.06.5 | Первичное описание фактического поведения. |

## Описание

| Поле | Значение |
| --- | --- |
| Наименование логическое | Активировать проверенную копию |
| Наименование физическое | `restore_activation.activate_candidate(storage_id, attempt_id, operation_id, ready_sha256, *, confirm_restore=False, confirm_format_migration=False, profile_dir=None, timeout=30.0)` |
| Назначение | Локальный метод Python. HTTP-маршрут и Swagger не предусмотрены. |
| Потребители | [UC-08](../../BA/UC.MLC.08_RestoreBackup.md). Явное подтверждение выбранной резервной копии. |

## Параметры входные

| Параметр | Тип | Обяз. / по умолчанию | Описание и пример |
| --- | --- | --- | --- |
| storage_id / attempt_id / operation_id | UUID | Да | Хранилище, подготовленная попытка и команда активации. |
| ready_sha256 | str | Да | SHA-256 проверенного отчёта готовности кандидата. |
| confirm_restore | bool | False | Для применения требуется True. |
| confirm_format_migration | bool | False | Отдельное подтверждение смены формата, когда оно требуется. |
| profile_dir / timeout | путь / секунды | None / 30 | Контекст локального обслуживания и бюджет проверки. |

## Параметры выходные

| Параметр | Тип | Наличие | Описание |
| --- | --- | --- | --- |
| ActivationResult | dataclass | При результате | Операция, хранилище, состояние, поколение и служебное предупреждение. |

## Алгоритм

| Шаг | Действие |
| --- | --- |
| 1 | Взять блокировку обслуживания и проверить неизменность отчёта, кандидата и ожидаемого состояния регистрации. |
| 2 | Зафиксировать промежуточное состояние переключения. Повторно проверить кандидата перед публикацией активного пути. |
| 3 | Опубликовать новое активное состояние. Повтор незавершённой операции возвращает признак pending. |

## Коды ошибок и особые исходы

| Код или исход | Значение |
| --- | --- |
| ActivationError | Нет подтверждения, неверная связь с готовым кандидатом или изменилось ожидаемое состояние. |

## Примечания

Подготовка кандидата и активация разделены. Процедура не подменяет рабочую SQLite вручную и не импортирует ZIP истории.

## Ссылки на связанные материалы

- [src/max_logistics_collector/restore_activation.py](https://github.com/andreigkuznetsov/max-logistics-collector/blob/2f7a99f0c95b26deea30e7c97c6b9241f46846d4/src/max_logistics_collector/restore_activation.py)
- [src/max_logistics_collector/restore_candidate.py](https://github.com/andreigkuznetsov/max-logistics-collector/blob/2f7a99f0c95b26deea30e7c97c6b9241f46846d4/src/max_logistics_collector/restore_candidate.py)
- [docs/restore-activation.md](https://github.com/andreigkuznetsov/max-logistics-collector/blob/2f7a99f0c95b26deea30e7c97c6b9241f46846d4/docs/restore-activation.md)
- [tests/test_restore_activation.py](https://github.com/andreigkuznetsov/max-logistics-collector/blob/2f7a99f0c95b26deea30e7c97c6b9241f46846d4/tests/test_restore_activation.py)

Основания версии и границы проверки приведены в навигаторе пакета.
