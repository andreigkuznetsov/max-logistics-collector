> **Архив, не действующие требования или план.** Исходный документ из commit
> `ee85c42e03e63e4bb49607f45a4c82c91bd4f3cc` сохранён ниже без изменения текста.
> Упрощение MVP от12.11.2026 заменяет конфликтующие правила.
> Текущие [R01–R22](analytics-reporting-requirements.md#требования-mvp),
> [статус](mvp-requirements-status.md) и [план](integration-plan.md).

# Текущий статус реализации

Новый ограниченный PR поверх main152c5db: [Qt-окно сообщений/случаев и v5](desktop-cases.md).
Это ручной слой экрана, не завершение автоматического R03, всего R19 или MVP.
Ниже сохранены исторические срезы со своими SHA; этот PR не объявлен слитым.

Сверка 11.11.2026: main `02da317d057ada0d02ad1c3303d2b12291b148fd` после #59,
дерево полностью совпало с независимо проверенным `7a5ba199123af7ded5d2d3fa447c5806fadac251`.
Исторические данные открытых #60/#62/#64 приведены отдельно, без нового запуска. Прежние библиотечные измерения 05.11.2026 и E1 на runtime
8690ee6 сохранены; [приёмка E1](e1-acceptance.md) относится к PR #22.
Это не приёмка регулярного сборщика или готовности к передаче заказчику.
Ниже явно разделены прежние библиотечные проверки и последующий реальный E1.

## Реализовано и проверено локально

Проверки выполнены на Windows 10 x64 10.0.19045, CPython 3.14.10, SQLite 3.50.4,
локальном NTFS, с синтетическими сообщениями и временными БД.
Результаты и границы инъекций приведены в связанных контрактах и
[журнале тестирования](testing.md); старые числа не являются новым прогоном.

| Область | Реализация main и доступный API | Доказательства и ограничения |
| --- | --- | --- |
| Хранилище | [Store](../src/max_logistics_collector/storage/sqlite.py): исходная v1 и явные аддитивные расширения v2 автора/v3 каталога/v4 связей ответов, запуски, observe/retry, версии и публичное чтение | [Контракты](module-contracts.md), [первое наблюдение](first-observation.md), [merge](merge-observations.md), [чтение](read-api.md), [v2](reply-author-enrichment.md); открытие само не мигрирует |
| Первый реестр #53 | [message_register](../src/max_logistics_collector/message_register.py), синтаксический [парсер](../src/max_logistics_collector/flight_candidates.py), только публичное чтение Store | Базовые четыре листа и отдельная диагностика; с #59 добавлены входящие ответы/лист детализации, только выбранный набор. По дате сообщения, с каталогом/годом ±10 (#55), не статистика нарушений. [Контракт прототипа](message-register.md), правила MVP отдельно |
| Каталог/дата #55 | [CLI/API импорта](terminal-catalog.md), текущие терминалы/история ревизий, уникальная дата ±10; явная v2→v3 после проверенного backup | Синтетические rollback/no-op/backup/restore/B5; редактор и effective-date модель не реализованы, обычное открытие не мигрирует |
| MAX-прототип | [max_browser](../src/max_logistics_collector/max_browser.py), experiment, навигация и Reply-обогащение из #22/#45 уже в main | Это ограниченные инструменты, не принятый регулярный исполнитель; реальная/ручная приёмка только конкретного набора |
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

E1 слит в [PR #22](https://github.com/andreigkuznetsov/max-logistics-collector/pull/22). На 8690ee6 подтверждены отдельная авторизация, конкретный DOM/пояс UI,
два реальных прохода, 14 уникальных ключей/28 наблюдений/14 версий и публичный reopen.
Coverage unknown; это не полнота периода и не готовность регулярного адаптера.
[Матрица приёмки](e1-acceptance.md), [охват периода #41](https://github.com/andreigkuznetsov/max-logistics-collector/issues/41),
[история остановок и запрет повторять завершённую попытку](e1-resumption.md).

Последующий ограниченный прототип #45 также слит. Для его набора пользователь
подтвердил наличие 14 сообщений и правильность 14 авторов; это не приёмка всех
будущих книг, полноты истории или регулярного сбора. [Матрица #45](pr45-acceptance.md).

## Открытые PR — не main

#53/#55/#59 уже в main: каталог/год, [Store v4/история связей/Excel](reply-storage-v4.md).
Полный аудит #79 на7f11 с независимой приёмкой fix80 на7a применим к merge59:
дерево merge02da совпадает с7a, runtime не менялся.
Открыты только следующие #60 → #62 → #64 со старыми heads. Ограниченный обход,
предварительные записи и headless/recovery из них ещё не main. Их обновление
должно сохранить guards #71–#73/#80 и пройти собственное review нового SHA.
[Порядок, heads, ревью и барьеры](integration-plan.md).

На `4a7bf3e0b92ac398aba6f5b0dd489c6419dab6f8` обработка сохранённого набора завершена:
806 устойчивых ключей, 806 известных авторов, 806 собственных цитат проверены,
156 подтверждённых рёбер и 650 карточек без исходящей цитаты. Публичный reopen и
обратное чтение частного Excel подтверждены [техническим итогом](https://github.com/andreigkuznetsov/max-logistics-collector/pull/64#issuecomment-6760135633).
Это результаты прежнего реального запуска, а не новое чтение БД/тестирование
в этой документационной сверке. Ручная приёмка 14 старых записей не расширяется
до 806; coverage остаётся unknown. [Восемь старых UUID, emoji и #66](remaining-evidence.md).


После этого результата head #64 изменён только локальными тестами/документами
#66 на `1503712a016d45f5590b27670c4478408de31bed`: независимые 53 passed,
[точное ревью](https://github.com/andreigkuznetsov/max-logistics-collector/pull/64#pullrequestreview-5839344263).
Рабочий src совпадает с 4a7b; нового MAX/пользовательского чтения или приёмки нет.
Журналы #51/#67 уже интегрированы; конфликты документов #53 разрешены с
сохранением действующих требований. Исторический барьер после #55 снят принятым #68; последующий досрочный v4-аудит #79
и fix80 проверены до merge59. Актуальный счётчик1 от checked7f записан в журнале.

## Запланировано и отсутствует

В main есть экспериментальный браузерный адаптер; принятого регулярного
исполнителя, планировщика, пользовательского B6, GUI, официального бота,
полной бизнес-классификации и производственной отчётности пока нет. Есть только
предварительный синтаксический парсер/Excel #53/#55/#59 в описанных выше пределах. В открытых PR часть этих возможностей
реализована как прототип; сущность нарушения, ручные решения и регулярный маршрут
по дате рейса отсутствуют и там. [Матрица всех требований](mvp-requirements-status.md).
[Проект backup/повторного сбора](backup-restore.md) реализован
в части B1–B5 и #7, но не завершает пользовательскую приёмку #3/B6.
Автоматическое journal recovery, безопасный capture и production epoch отсутствуют
и не разрешены. [ADR 006](decisions/006-recovery-copy.md) и исследовательские
документы сохраняют историю прежнего направления; [ADR 007](decisions/007-backup-and-recollection.md)
задаёт путь backup/restore, а не доказательство эксплуатационной готовности.
