# Текущий статус реализации

Библиотечная сводка сверена 05.11.2026; E1 актуализирован 06.11.2026 по
[итоговой приёмке](e1-acceptance.md) runtime 8690ee6 в рамках PR #22.
Это не приёмка регулярного сборщика или готовности к передаче заказчику.
Ниже явно разделены прежние библиотечные проверки и последующий реальный E1.

## Реализовано и проверено локально

Проверки выполнены на Windows 10 x64 10.0.19045, CPython 3.14.10, SQLite 3.50.4,
локальном NTFS, с синтетическими сообщениями и временными БД.
Результаты и границы инъекций приведены в связанных контрактах и
[журнале тестирования](testing.md); старые числа не являются новым прогоном.

| Область | Реализация main и доступный API | Доказательства и ограничения |
| --- | --- | --- |
| Хранилище | [Store](../src/max_logistics_collector/storage/sqlite.py): схема v1, запуски, observe/retry, версии и публичное чтение | [Контракты](module-contracts.md), [первое наблюдение](first-observation.md), [merge](merge-observations.md), [чтение](read-api.md); tests/test_storage_*.py |
| P1/P2 | [access](../src/max_logistics_collector/access.py), [managed](../src/max_logistics_collector/managed.py): gate, bootstrap/rebind, managed_open и владение ресурсами | [Gate](session-gate.md), [managed opening](managed-opening.md); кооперативная защита одного профиля, не произвольных внешних клиентов |
| B1 | [backup](../src/max_logistics_collector/backup.py), managed Store.backup_to: SQLite Backup API исправного соединения, проверка standalone-копии | [B1](managed-backup.md), [тесты](../tests/test_backup.py); не открытие аварийного source |
| B2 | [backup_catalog](../src/max_logistics_collector/backup_catalog.py), managed Store.publish_backup: manifest/index, latest/previous, ротация | [B2](backup-catalog.md), [тесты](../tests/test_backup_catalog.py); не выбор по mtime |
| B3 | [restore_candidate](../src/max_logistics_collector/restore_candidate.py): restore_preparation/restore_import_preparation, inspect_backup/prepare_backup/release_preparation | [B3](restore-candidate.md), [тесты](../tests/test_restore_candidate.py); явный выбор/согласие, pin и READY, без активации |
| B4 | [restore_activation](../src/max_logistics_collector/restore_activation.py): activate_candidate, complete_activation, cancel_activation, activation_status | [B4](restore-activation.md), [тесты](../tests/test_restore_activation.py); descriptor format 2, явное согласие и разрешение pending |
| B5 | [collection_workflow](../src/max_logistics_collector/collection_workflow.py): managed_collection, initial backup, finish_run с отдельным backup-исходом, retry_backup, plan_recollection | [B5](collection-workflow.md), [тесты](../tests/test_collection_workflow.py); долг backup блокирует новый start, план не читает MAX |
| Незавершённые запуски (#7) | [run_recovery](../src/max_logistics_collector/run_recovery.py): run_maintenance, list_running_runs, interrupt_runs, resume_collection | [Контракт #7](run-recovery.md), [тесты](../tests/test_run_recovery.py); явный выбор/подтверждение, тот же gate, без автоматического interrupted |

Исправление [#34 / PR #37](https://github.com/andreigkuznetsov/max-logistics-collector/pull/37)
не принимает текст extraction_error при первом наблюдении и merge. Независимо
проверены 151 целевой тест и отрицательный контроль на исходной базе (5 failed,
4 passed); [ревью](https://github.com/andreigkuznetsov/max-logistics-collector/pull/37#pullrequestreview-5788794259).
NULL остаётся неизвестным текстом, complete('') — известной пустой строкой;
диагностика сохраняется в payload. Исторические данные не исправляются автоматически.

## Реализовано, но целевая среда ещё не подтверждена

Перечисленные API существуют, однако Windows Server 2019/2022, cross-session,
RDP/расписание и естественные аварийные сценарии не подтверждены. Процессные тесты
и инъекции ошибок не доказывают power loss или физический отказ диска.
Возврат к проверенному backup реализован; восстановление самого повреждённого
source по journal — другая, отсутствующая возможность.

E1 разработан в отдельном [PR #22](https://github.com/andreigkuznetsov/max-logistics-collector/pull/22). На 8690ee6 подтверждены отдельная авторизация, конкретный DOM/пояс UI,
два реальных прохода, 14 уникальных ключей/28 наблюдений/14 версий и публичный reopen.
Coverage unknown; это не полнота периода и не готовность регулярного адаптера.
[Матрица приёмки](e1-acceptance.md), [охват периода #41](https://github.com/andreigkuznetsov/max-logistics-collector/issues/41),
[история остановок и запрет повторять завершённую попытку](e1-resumption.md).

## Запланировано и отсутствует

В main нет браузерного адаптера MAX и регулярного исполнителя, планировщика,
пользовательского B6/безопасной диагностики, GUI, официального бота, бизнес-парсинга,
нормализации и отчётов. [Проект backup/повторного сбора](backup-restore.md) реализован
в части B1–B5 и #7, но не завершает пользовательскую приёмку #3/B6.
Автоматическое journal recovery, безопасный capture и production epoch отсутствуют
и не разрешены. [ADR 006](decisions/006-recovery-copy.md) и исследовательские
документы сохраняют историю прежнего направления; [ADR 007](decisions/007-backup-and-recollection.md)
задаёт путь backup/restore, а не доказательство эксплуатационной готовности.
