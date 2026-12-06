# FUNC.set_manual_author. Записать ручное имя автора

FUNC.set_manual_author    Сборщик MAX 0.2.0, сборка 2026.12.06.5

## Таблица изменений

| Дата | Автор | Основание | Содержание |
| --- | --- | --- | --- |
| 06.12.2026 | Проектная документация сборщика | Сборка 2026.12.06.5 | Первичное описание фактического поведения. |

## Описание

| Поле | Значение |
| --- | --- |
| Наименование логическое | Записать ручное имя автора |
| Наименование физическое | `storage.sqlite.Store.set_manual_author(key, name, *, expected_event)` |
| Назначение | Операция слоя хранения Python/SQLite. |
| Прямая инициация | [UC-09](../../BA/UC.MLC.09_SetManualAuthor.md) через CorrectionSession.set_manual_author. |

## Параметры входные

| Параметр | Тип | Обяз. / по умолчанию | Описание и пример |
| --- | --- | --- | --- |
| key | MessageKey | Да | Полный ключ выбранной карточки. |
| name | str \| None | Да | Проверенное имя или None для снятия ручного значения. |
| expected_event | int \| None | Да | Последнее событие ручного имени, ожидаемое вызывающей стороной. |

## Параметры выходные

| Параметр | Тип | Наличие | Описание |
| --- | --- | --- | --- |
| результат | None | Да | При изменении в SQLite добавляется событие. При совпадении событие не дублируется. |

## Описание логики выполнения

| Шаг | Действие |
| --- | --- |
| 1 | Проверить имя, версию схемы и отсутствие активного сбора. |
| 2 | В транзакции найти сообщение по полному ключу и сравнить последнее ручное событие с ожидаемым. |
| 3 | При отличии имени записать новое событие manual_author_events. |

## Ошибки и атомарность

| Код или исход | Значение |
| --- | --- |
| ValidationError | Пустое имя, карточка не найдена или ручное имя изменилось со времени чтения. |
| UnsupportedSchemaError / RunStateError | Нужна поддерживаемая схема либо завершение активного сбора. |

## Примечания

Событие изменяет локальное ручное имя. Сетевые свидетельства и сообщение в MAX остаются отдельными данными.

## Ссылки на связанные материалы

- [src/max_logistics_collector/storage/sqlite.py](https://github.com/andreigkuznetsov/max-logistics-collector/blob/1844b2848314cfb0c6f8530f55b8560dc8a1c63e/src/max_logistics_collector/storage/sqlite.py)
- [src/max_logistics_collector/flight_corrections.py](https://github.com/andreigkuznetsov/max-logistics-collector/blob/1844b2848314cfb0c6f8530f55b8560dc8a1c63e/src/max_logistics_collector/flight_corrections.py)
- [docs/author-enrichment.md](https://github.com/andreigkuznetsov/max-logistics-collector/blob/2f7a99f0c95b26deea30e7c97c6b9241f46846d4/docs/author-enrichment.md)

Основания версии и границы проверки приведены в навигаторе пакета.
