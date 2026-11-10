# Независимый общий системный аудит main после PR #55 — Issue #68

Дата: 10.11.2026. Независимая проверка и собственные тесты завершены; найденные дефекты не исправлялись этим аудитом. **Переход к фактическому PR #59 пока блокирует Issue #72.** Это полный отчёт, а не план аудита или разрешение merge.

## Объект и независимость

Проверяется весь tracked runtime фиксированной main `8fa36f96ec9af64cda42c4a8d49ba06980e9254d`, обычный merge PR #55. Исходная база сравнения — commit последнего завершённого общего аудита `c1feb5b3b67f9a9335ac083ba389e70f5186ce49`. Проверяемый detached worktree отделён от worktree подготовки документационного отчёта. До проверки подтверждены корень Git, remote GitHub проекта, worktree list, detached HEAD и чистота, включая untracked files. Рабочий код и тесты проверяемого состояния не изменяются.

Действующие организационные инструкции прочитаны из отдельного main worktree на `ead42acaf74b57e657065905ed99ce316df80009`: `AGENTS.md`, `docs/review-process.md`, `docs/interface-investigation.md`. Последующий PR #70 изменил только три Markdown-файла, а не runtime, tests или dependencies. Это не подмена audit SHA новым main. Исторический план первого аудита внутри проверяемого commit не интерпретируется как новая задача.

Аудитор `/root/system_audit68` — реально запущенный отдельный агент без участия в реализации и без наследования переписки реализации. Независимые участники `/root/system_audit68/storage_recovery` и `/root/system_audit68/browser_runtime` запущены с `fork_turns=none`; они также не участвовали в реализации и не меняют проверяемый код. Руководитель самостоятельно читает назначенный ему код, проверяет выводы участников и отвечает за интеграционные проверки и итог. Отдельные ID сессий, помимо этих доступных canonical agent ID, не предоставлены. Инструмента удаления агента нет; по окончании будут зафиксированы фактические статусы `completed`, без утверждения об удалении.

Открытые PR #59/#60/#62/#64 не входят в объект. Store v4, граф ответов, предварительные журналы и общий протокол восстановления UI из этих веток не считаются возможностями проверенной main.

## Учёт интервала

Фактическая first-parent история от `c1feb5b3b67f9a9335ac083ba389e70f5186ce49` до `8fa36f9` состоит из merge PR, без прямых first-parent commits вне них. Рабочие PR: **#37, #22, #45, #53, #55 — 5**. Документационные: #38/#36/#40/#43/#44/#49/#51/#67 — 0. После `8fa36f9` документационный merge #70 добавляет 0. Источники — first-parent Git history и сохранённые полные merge patches/accounting основного агента; название PR само по себе не использовано как классификация. Ранние системные delta-отчёты зависимых веток и ревью отдельных PR не сбрасывают интервал.

Этот аудит сам по себе не является разрешением merge, закрытия Issue, релиза или приёмки MVP. Публикация окончательного полного отчёта, регистрация замечаний и проверка блокеров выполняются отдельно. Пока условия завершения и блокеры не разрешены, считать текущий счётчик сброшенным нельзя.

## Карта статического охвата

| Участник | Прочитанный runtime и связи |
| --- | --- |
| `/root/system_audit68` | `cli.py`, `__main__.py`, `__init__.py`, `terminal_catalog.py`, `catalog_import.py`, `flight_candidates.py`, `message_register.py`, `business_register.py`, `pyproject.toml`; дополнительно интеграционные участки `storage/catalog.py`, `storage/health.py`, `storage/sqlite.py`, `period_trial.py`, `restore_activation.py`, `max_browser.py`, `reply_author.py` |
| `/root/system_audit68/storage_recovery` | Все `storage/*.py`; `access.py`, `managed.py`, `private_files.py`, `descriptor_control.py`, `backup.py`, `backup_catalog.py`, `restore_candidate.py`, `restore_activation.py`, `run_recovery.py`, дополнительно `collection_workflow.py` и исследовательские tracked helper scripts |
| `/root/system_audit68/browser_runtime` | `max_browser.py`, `experiment.py`, `reply_ui.py`, `reply_author.py`, `reply_author_session.py`, `reply_diagnostics.py`, `private_diagnostics.py`, `history_probe.py`, `history_probe_session.py`, `chat_navigation.py`, `clock_probe_session.py`, `period_trial.py`, `author_enrichment.py`, `author_resolution.py`, `collection_workflow.py` |

Все tracked `src/**/*.py` распределены и прочитаны. Проверены публичные модели/методы, ошибки, транзакции, ресурсы, фиксированные CLI-ошибки, optional dependencies и взаимодействия между модулями, а не только diff последних PR. Отдельные журналы участников уточняют конкретно прочитанные тесты и контракты; отчёт не выдаёт просмотр одного модуля за обзор всего проекта.

Руководителем полностью прочитаны `tests/test_message_register.py`, `tests/test_terminal_catalog.py`, `tests/test_cli.py`; прочитаны нормативные R01–R22, матрица реализации, architecture/implementation-status, module-contracts, terminal-catalog/message-register, operations, integration-plan, audit-log, testing, remaining-evidence, interface-investigation и контракты активации в релевантном объёме. Участники изучили соответствующие storage/managed/backup/recovery/browser tests и контракты в объёме, точно перечисленном в приложениях; полного построчного чтения каждого исторического теста не заявляется. Весь доступный test suite выполнен с отдельно раскрытыми первоначальными skips и их адресным запуском.

## Нормативные R01–R22 и фактическая main

Сопоставление использует нормативный документ, матрицу и прочитанный код. Согласованное требование не принимается за факт реализации. Планируемое отсутствие функций ниже не записано как дефект уже реализованного контракта.

| R | Фактическая граница `8fa36f9` |
| --- | --- |
| R01 | Ограниченный E1 для одного явно подтверждённого чата; свежие полные ID, собственный текст/подписи в рамках DOM-контракта. Распознавания изображений нет. Эксплуатационная приёмка отдельно |
| R02 | Публичные Store readers и предварительный реестр сохранённого набора; absent/пустой текст не создаёт выдуманный текст. Уникальность по полному MessageKey, а не тексту/рейсу. Это не исчерпывающий реестр всего чата |
| R03 | Сущности нарушения/случая и ручного объединения нет; количество кандидатов рейса не выдаётся за число нарушений |
| R04 | В main нет хранения рёбер ответов. Store v4 и граф из открытого #59 исключены из аудита |
| R05 | Есть очередь причин предварительной проверки; `no_flight_unlinked` отличается от `incomplete_number`/`ambiguous_number`. Пользовательского редактора нет |
| R06 | Экспорт отбирает по message-period без обновления MAX; это явно не маршрут «дата рейса с … по …» |
| R07 | Автоматического поиска сообщений в расширенном окне отчётного периода нет; ±10 в парсере реализует другое правило R08 |
| R08 | Для DDMM — единственная корректная дата в пределах ±10 календарных дней включительно, год сообщения и соседние; explicit YY не заменяется ближайшим. Подтверждённая пара UI Europe/Moscow/+03:00 проверяется отдельно. Исходный текст/написание сохраняются |
| R09 | Нет автоматического поиска всех поздних входящих ответов до зафиксированной границы |
| R10 | Реестр сообщает «Связь не определена», а не «Ответа нет». Unknown coverage не повышается автоматически |
| R11 | Период «сегодня + три предыдущих дня» описан, автоматического исполнителя нет |
| R12 | B5 строит план повторного периода/пропусков, но MAX не читает и расписание/расширение пользовательского отчёта не реализует |
| R13 | Настроек расписания/папки и автоматического формирования отчёта нет. Общий gate существует как библиотечный механизм |
| R14 | Транзакции/история и отдельный долг backup реализованы; будущих кнопок повтор/отчёт по сохранённому/отмена нет |
| R15 | Модель `deleted_confirmed` и история есть; достоверного сигнала MAX и актуальной статистики нарушений нет. Неполное отсутствие карточки не создаёт удаление |
| R16 | Области/периоды Store и ограниченных проходов есть; автоматическое наблюдение всех поздних изменений вне диапазона не обещается |
| R17 | Есть named-sheet import, preview/explicit apply, stale/confirmation, объединённая иерархия, необязательный дивизион, история/атомарность/no-op. Полного редактора нет |
| R18 | История ревизий импорта — не effective-date модель; деловая книга явно обозначает текущую иерархию и неподтверждённую историческую применимость |
| R19 | Пользовательского производного слоя исправлений/связей/объединений/исключений нет |
| R20 | B1–B5, latest/previous, подготовка/активация и явное разрешение running реализованы как API. Полного B6/allowlist диагностического пакета нет; private diagnostics не подменяют этот пакет |
| R21 | Есть ограниченные браузерные инструменты и ручной вход; штатный headless/scheduler → ручная авторизация не принят. Возможности открытого #64 не приписаны main |
| R22 | Есть локальные ограниченные попытки получения controls и общий бюджет отдельных действий; общего протокола восстановления UI из #64 в main нет. Потеря цели/неизвестный исход останавливает соответствующий маршрут, предварительная идентичность не выдумывается |

## Собственные проверки

Среда собственных проверок: Windows 10 x64 `10.0.19045`, AMD64, CPython `3.14.10`, SQLite `3.50.4`, локальный NTFS; новое editable окружение с `[test,report,experiment]`, pytest `8.4.2`, openpyxl `3.1.5`/et-xmlfile `2.0.0`, Playwright `1.64.1`, matching локальный Chromium 1248. Свой интеграционный script дополнительно вывел Python/SQLite/platform. `PYTHONPATH` не используется вместо установки. Браузерные запросы synthetic tests перехватываются локальными фикстурами; Chromium из существующего cache, без скачивания и без пользовательского профиля. `PLAYWRIGHT_BROWSERS_PATH` передан только дочерним процессам. Cache/настройки существующих окружений не изменяются.

| Проверяющий / проверка | Собственный результат и границы |
| --- | --- |
| Руководитель: один полный `python -m pytest -q -ra --basetemp FRESH_TEMP -p no:cacheprovider` | **1017 passed, 56 skipped, 0 failed**, `1031.25 s` pytest / `1031.932 s` wall, exit 0. 10.11.2026 16:17:37–16:34:49 MSK. Все 56 skips — `tests/test_max_browser.py` из-за отсутствия его hardcoded worktree-local `.playwright/browsers`; остальные synthetic history/browser fixtures использовали переданный matching cache |
| Руководитель: только ранее skipped `local_page` cases | **56 passed, 49 deselected, 0 skipped/failed**, `125.12 s` pytest / `125.639 s` wall, exit 0. Отдельный внешний harness. SHA-256 оригинала и копии `23a8edcd8da4d2200654dd11215dd399fd711270244293b42831a4a6dcc14e2c`; оба равны. Это отдельная проверка прежних skips, а не исправленный результат первого полного прогона |
| Руководитель: новая композиция v3 import → B2 backup → B3 prepare → B4 activation → public snapshot и Excel | exit 0, `3.266 s` вместе с календарной property-проверкой. Каталог/вся история и публичные сообщения/runs/observations/versions после restore равны исходным. До активации обе книги записаны и проверены обратным чтением. После активации действующий trial-export **отказал** с `registered_input_path_mismatch`, как прямо требует его текущий контракт. Байты исходной A и активного candidate сохранены; это не объявлено успешным сквозным post-restore Excel-маршрутом |
| Руководитель: независимое календарное свойство DDMM | **50 416 случаев**: все календарные дни 2023–2028 и расстояния −11…+11. Принимается ровно соответствующая дата на расстоянии ≤10; ±11 отвергнуты. Включены високосность и декабрь/январь. Это дополнительный oracle к параметризованным explicit-YY/calendar/UI-zone тестам общего набора |
| `/root/system_audit68/storage_recovery`: отрицательный B5 COMMIT+ROLLBACK | Финальный script exit 0, `1.055 s`, дефект SR-1 подтверждён. Первый запуск собственного probe упал из-за незакрытого дополнительного reader в helper, а не из-за отказа продукта; лог сохранён. Исправлен только scratch helper через явное `closing`, новый TEMP; runtime и repo tests не менялись |
| `/root/system_audit68/storage_recovery`: canonical timestamp health | exit 0, `3.488 s`, canonical baseline + два эквивалентных неканонических представления; SR-2 подтверждён строго в пределах SQL fault injection |
| `/root/system_audit68/browser_runtime`: два отрицательных DOM случая | Первый script exit 0, `2.943 s`: BR-2 подтверждён; BR-1 получил TimeoutError/outsideClicks=0. Причина этого отдельного synthetic timeout не установлена; исходный результат сохранён, не назван устранённым |
| `/root/system_audit68/browser_runtime`: узкий диагностический повтор только BR-1 | exit 0, `1.761 s`: валидный contract, XPath count 1, `contains=false`, внешний input и принятие key B подтверждены. Сохранены counts/stages/локальная DOM-диагностика. Основание повтора — недостающий call log первого отказа; BR-2 не повторялся, тайм-ауты/код адаптера не менялись |

Новый короткий basetemp вне Git использован отдельно для полного прогона. Supplemental harness копирует только неизменённый `test_max_browser.py` в новый TEMP, проверяет равенство байтов/SHA-256, создаёт новый junction к существующему read-only cache и выбирает только items, у которых `local_page` входит в `fixturenames`. Уже выполненные случаи общего набора не повторяются. Basetemp — отдельный новый соседний TEMP, вне дерева harness/junction; рекурсивной очистки junction нет. Node IDs, точный digest, команда и результат сохраняются отдельно.

Полный прогон не повторялся. После него выполняются только обоснованные ранее отсутствовавшие/отрицательные проверки; никакого увеличения бюджета ради зелёного результата нет. `pytest-full.log` сохранён в исходной кодировке PowerShell UTF-16LE BOM; метаданные времени — отдельный JSON. Исходные failures/skips и последующие результаты не объединяются в один фиктивный запуск.

Процедурное ограничение: два коротких storage probes участник запустил без `-B`, поэтому Python создал ignored `__pycache__` в source worktree. Это не изменение tracked исходников/тестов/HEAD; участник обнаружил и явно сообщил запись. Кэши не очищались. Основной полный прогон, собственные интеграционные проверки и supplemental harness руководителя используют `PYTHONDONTWRITEBYTECODE=1`; браузерные probes — `-B`. Итоговая проверка неизменности относится к tracked файлам и Git HEAD, а не к обещанию отсутствия любых ignored файлов.

## Подтверждённые замечания и границы блокировки

| ID | Приоритет / тип | Установленный результат | Граница блокировки / регистрация |
| --- | --- | --- | --- |
| BR-1 | P1, дефект границы native input и принадлежности данных | Принятый `DomContract.menu_button` через relative XPath выходит за pinned карточку. Внешняя кнопка нажата; свежая same-chat ссылка B принимается для выбранной A/body A | [Issue #72](https://github.com/andreigkuznetsov/max-logistics-collector/issues/72). **Блокирует переход к фактическому #59**, поскольку его native reply flow использует общий `_copy_key`. Требуется ограниченное исправление/регрессия и независимая перепроверка нового SHA |
| BR-2 | P1, дефект принадлежности автора | После свежего key A fixture переиспользует тот же connected узел как B/Bob с тем же текстом. `resolve(A)` принимает Bob/message_header | [Issue #73](https://github.com/andreigkuznetsov/max-logistics-collector/issues/73). Блокирует затронутое author enrichment и новые browser-запуски через него. Сам по себе не доказывает дефект только чтения уже принятой БД; не расширяется автоматически на другой branch resolver.find в #59 |
| SR-1 | P2, дефект B5 при неопределённой транзакции | После отказа COMMIT и ROLLBACK same-session get_run/finish retry возвращают failed/not_required, хотя независимый диск и reopen показывают running | [Issue #71](https://github.com/andreigkuznetsov/max-logistics-collector/issues/71). Блокирует дальнейшее развитие/приёмку error/retry пути B5 до исправления; не является самостоятельным блокером всего #59 |
| SR-2 | P3, подтверждённый узкий пробел representation health | Эквивалентные неканонические UTC timestamps проходят schema/integrity/FK/history/bootstrap/B1/B2, но точный retry получает IdempotencyConflictError | [Подпункт существующей Issue #3](https://github.com/andreigkuznetsov/max-logistics-collector/issues/3#issuecomment-6768860048). Неблокирующее: требует искусственного direct-SQL нарушения канонического представления; нормальный Store API так не пишет |

BR-1: [выбор control](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/src/max_logistics_collector/max_browser.py#L427) и [native click](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/src/max_logistics_collector/max_browser.py#L447) не доказывают `node.contains(button)`. [Guard](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/src/max_logistics_collector/max_browser.py#L385) проверяет подключённость/уникальность самой карточки, а [контракт](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/docs/e1-runtime.md#L475) требует потомка сообщения. Expected: отказ до чужого input, counter=0, key не принят. Actual: count=1, contains=false, outside_clicks=1, key=B. Это дефект исполнения допустимого для текущего validator locator, а не утверждение, что приватная текущая конфигурация пользователя содержит XPath. Фактических изменений MAX не было. Исправление — строгое descendant selection/проверка той же карточки непосредственно перед input, с сохранением существующих nonce/full-ID/deadline/rerender ограничений.

BR-2: [find](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/src/max_logistics_collector/reply_author.py#L81) оставляет ранее скопированный key, а [own-header ветвь resolve](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/src/max_logistics_collector/reply_author.py#L115) принимает текущее имя после проверок только текста/connected state. Expected: чужое имя не принимается. Actual: request=A, accepted Bob/message_header, same connected node=true, current source=B. Последующий путь [enrich_pass](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/src/max_logistics_collector/author_enrichment.py#L36) записал бы это author-only наблюдение для A; Store COMMIT в самом probe не выполнялся. Нельзя переносить это доказательство на факт реального reuse в MAX или объявлять неверными исторически вручную принятые 14 имён. Нужна регрессия на same node/same text/different source association; одного connected handle недостаточно.

SR-1: [CollectionSession._check](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/src/max_logistics_collector/collection_workflow.py#L76) не запрещает provisional connection state, [finish retry](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/src/max_logistics_collector/collection_workflow.py#L220) доверяет локально видимому failed. [get_run](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/src/max_logistics_collector/storage/sqlite.py#L323) читает ту же connection. Двойной отказ оставляет UPDATE незавершённым; close откатывает его. Expected: сессия требует безопасного close/reopen и не возвращает durable finish. Actual: успешный ответ failed/not_required расходится с saved running. Это не новый дефект самого RunMaintenance: [его guard](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/src/max_logistics_collector/run_recovery.py#L47) уже специально закрывает такой путь. Исправление ограничить безопасным состоянием B5, не коммитить автоматически неопределённую транзакцию.

SR-2: [public reader normalization](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/src/max_logistics_collector/storage/sqlite.py#L252) и [history checks](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/src/max_logistics_collector/storage/health.py#L87) нормализуют instant, но [observe retry](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/src/max_logistics_collector/storage/sqlite.py#L354) сравнивает сырой serialized TEXT с canonical `_utc_text`. Expected для health boundary: отказ от неканонической сохранённой формы; не автоперезапись. Actual: healthy admission/backup проходит, exact retry конфликтует. Показана только замена canonical Z на эквивалентный `+00:00`/короткий Z в новой synthetic БД прямым SQL. Это не нормальный API-путь и не повод заявлять общую порчу истории или происхождение ошибки в пяти новых PR.

Все самодостаточные обезличенные scripts, actual outputs, exact line links и критерии исправления приведены в приложениях участников ниже и в зарегистрированных Issue/комментарии; публикация не зависит от доступа к локальным probe.py. Скрипты не являются изменением приложения. Поиск дублей и публикацию выполняет основной агент; авторство и выводы участников сохраняются.

## Оценка следующего шага #59

**Сейчас переходить к интеграции всего PR #59 нельзя: BR-1 — блокер используемой им общей browser identity/input границы.** Устранить его отдельным ограниченным PR, сохранить действующие бюджеты/проверки, выполнить независимую перепроверку нового exact SHA и итогового diff. BR-2 отдельно устранить до дальнейшего развития/новых запусков соответствующего author enrichment; SR-1 — до развития/приёмки B5 error/retry пути. SR-2 остаётся отдельным P3 подпунктом. Никакого массового рефакторинга этим аудитом не разрешается.

Затронутость фактического #59 руководитель оценил по сохранённому описанию, file diff `f582cd87ed6c6b4e9bfa66dae1ec14769053f360..093dd0f59236fa9c0d00f48e2669c36974303473` и точечному read-only call graph. Это не включение будущего кода в проверенную main и не общий аудит #59. PR содержит Store v4, миграцию/health/backup, relation history, Excel **и native browser linking**. `history_reply.confirm_relation`, QuoteProbeAdapter/SafeReplyAdapter вызывают общий `_copy_key`, поэтому BR-1 непосредственно относится к фактическому следующему шагу. Он не сводится к гипотетической изолированной отчётной проекции.

B5 `CollectionSession.finish_run/get_run` #59 не меняет и не вызывает; его reply_processing использует низкоуровневый Store.finish_run. Поэтому SR-1 не повышается в глобальный блокер только из-за общей зависимости Store. Конкретная own-header ветвь BR-2 также не объявляется автоматически дефектом всех новых relation callers: в #59 используются resolver.find и дополнительный свежий key до quote input. Это не заменяет проверки нового итогового PR после merge main.

После исправления блокирующей границы и надлежащего завершения/публикации аудита следующий #59 всё равно требует обычного обновления от новой main, разрешения документальных конфликтов без потери R01–R22, целевых v4/backup/restore/browser/Excel проверок, независимого ревью точного нового SHA и проверки принятого Development-исключения. Ни данный отчёт, ни зелёные тесты не разрешают merge/закрытие Issue/release. Проверка release должна относиться к точному release commit.

Документированное ограничение post-restore trial-export не включено в дефекты: exporter требует исходный `messages.sqlite3`, а B4 намеренно меняет единственный active path. Публичное чтение восстановленной v3 работает; пользовательский post-restore Excel-маршрут остаётся задачей будущей интеграции/B6. Отсутствующие desktop, scheduler, классификатор нарушений, effective-date каталог и v4 в этой main — план MVP, не нарушения реализованного контракта.

## Разделение доказательств и ограничения

Установка нового окружения, исходный `pip check` и проверка наличия Chromium выполнены основным агентом как подготовка; не заявляются собственными проверками аудитора. Прежние 459/80/703, ранние v3/system audits, #32/#55, исторические MAX 14/59/26 и 806/806/156, ручная приёмка старого набора/авторов и пользовательское согласование оформления имеют свои SHA/границы и не считаются новыми результатами этого аудита.

Нового реального MAX, ручной приёмки, чтения пользовательских БД/HTML/справочников/книг/профилей нет. Нет отправки сообщений или изменения содержимого MAX. Нет проверки Windows Server 2019/2022, RDP/cross-session/scheduler, физических аварий диска или power loss. Controlled fault injection, NTFS handles и process-kill в тестовых hook-точках не доказывают физическую durability. Кооперативный gate не защищает от произвольного стороннего writer/path replacement вне контракта.

Известные #47 (пять прежних synthetic deadline failures с неустановленной причиной) и #56 (прежний admission guard author-session root) сохраняют собственный неблокирующий статус. Зелёный новый case не объявляет их устранёнными. #65/#66 относятся к открытой ветке и не приписываются main.

## Итоговая фиксация состояния и передача

После всех собственных проверок, 10.11.2026 в 16:48:53 MSK, повторно прочитан полный HEAD: `8fa36f96ec9af64cda42c4a8d49ba06980e9254d`. Сверены сохранённые до проверки SHA-256 **74 tracked файлов `src`, `tests`, `pyproject.toml`**: изменённых файлов **0**. Git status, включая untracked entries, пуст. Ignored Python bytecode раскрыт выше отдельно. Проверяемый runtime и repo tests не исправлялись; merge/закрытия Issue не выполнялись.

Содержательная работа независимого руководителя завершена этим полным отчётом. Инструмент `list_agents` после получения двух подотчётов подтвердил `/root/system_audit68/storage_recovery` и `/root/system_audit68/browser_runtime` как **completed**. Для самого руководителя последняя доступная фиксация до отправки финального ответа — `running`; после передачи основной агент фиксирует его фактический `completed`. Инструмента удаления нет, удаление не заявляется. Ни один из этих проверяющих не участвовал в реализации проверяемого кода.

Отчёт готовится для публикации основным агентом с сохранением этого авторства, точного SHA, всех ограничений и самодостаточных примеров. Сам независимый руководитель не создавал внешних Issues/комментариев, не публиковал PR и не менял отчётную ветку. Регистрации #71/#72/#73 и подпункта #3 выполнил основной агент после dedupe по существующим задачам. Ссылка на этот полный отчёт появится на точном commit документационного PR; локальный scratch-файл сам по себе не считается уже опубликованной ссылкой или завершением всех организационных условий аудита.

Текущий интервал **5 рабочих PR** и исходная точка `c1feb5b3b67f9a9335ac083ba389e70f5186ce49` не обнуляются этим scratch-файлом или планом. Блокирующая граница #72 остаётся неисправленной; не отмечать последующий аудит принятым, будущую main/release проверенными или #59 разрешённым к merge. Исправления аудита допустимы отдельными ограниченными PR с независимым ревью; затем требуется перепроверка нового SHA и фактического итогового diff.

Приложения ниже содержат полные отчёты двух участников и полные самодостаточные тела четырёх зарегистрированных замечаний. Для публикационной обезличенной копии изменено только оформление служебных ссылок/машинных путей: точные локальные workspace-пути заменены `SOURCE_WORKTREE`, `CURRENT_MAIN_WORKTREE`, `EVIDENCE_DIR`; ссылки на локальные служебные артефакты обозначены именами файлов без несуществующего публичного hyperlink. Выводы, SHA, ID авторов, результаты, ограничения и исходные программы не изменялись. Оригинальные подотчёты и их SHA-256 сохранены в локальном evidence manifest. Самодостаточные scripts и реальные Issue permalink делают доказательства доступными без доступа к scratch-каталогам.
<!-- AUDIT68_APPENDICES -->


---

## Приложение A. Полный отчёт storage/recovery

# Независимый общий аудит #68: хранение, доступ, backup и recovery

## Проверяющий и точное состояние

- Реальный canonical ID субагента: `/root/system_audit68/storage_recovery`.
- Отдельный контекст: `fork_turns=none`, передана задача независимого обзора; авторская переписка не наследовалась. В реализации проверяемого кода проверяющий не участвовал.
- Проверенный head: **`8fa36f96ec9af64cda42c4a8d49ba06980e9254d`**, detached frozen checkout `SOURCE_WORKTREE`.
- Remote: `https://github.com/andreigkuznetsov/max-logistics-collector.git`; root/HEAD/remote/worktree list и чистота, включая untracked, проверены собственными read-only Git-командами. `git status --short --untracked-files=all` пуст.
- База фактического накопленного diff: **`c1feb5b3b67f9a9335ac083ba389e70f5186ce49`**. Прочитан весь назначенный runtime текущего head, а также фактический cumulative diff этой области. Инвентаризация не заменяла diff.
- Обязательные действующие `AGENTS.md` и `docs/review-process.md` прочитаны из `CURRENT_MAIN_WORKTREE`, commit **`ead42acaf74b57e657065905ed99ce316df80009`**. Исторический призыв выполнить первый аудит внутри frozen checkout не трактовался как актуальное задание.
- Проверяемые исходники, HEAD и существующие окружения не менялись. Созданы собственные evidence/repro-файлы вне frozen checkout и новые приватные синтетические TEMP-каталоги. **Процедурное ограничение:** короткие probes запускались без `-B` и создали ignored `__pycache__` в frozen checkout; это отдельно зафиксировано ниже, абсолютная файловая неизменность всех ignored entries не заявляется.

## Итог

Найден один подтверждённый дефект B5 после двойного отказа завершения транзакции (**P2**) и один подтверждённый неблокирующий пробел валидатора сохранённого времени на SQL fault injection (**P3**). Оба поведения существовали уже до базы данного интервала; они обнаружены полным системным обзором, а не приписаны новым PR.

На обычном пути Store v1/v2/v3, backup/restore, ACL и владения ресурсами самостоятельных блокирующих замечаний в назначенной области не установлено. Это ограниченный вывод данной части общего аудита, а не подтверждение готовности всего продукта или реального MAX.

P2 блокирует развитие и приёмку затронутого B5 error/retry-пути до исправления и независимой перепроверки. **Не блокирует весь фактический #59:** ведущий отдельно проверил его diff/call graph — Store v4, миграции/backup и native browser linking не меняют и не вызывают `CollectionSession.finish_run/get_run`, а `reply_processing` использует raw Store.finish_run. Это не предположение о «только Excel». Собственная проверка head #59 этому субагенту не поручалась; основание разграничения передано ведущим. P3 #59 не блокирует. Итоговое решение учитывает замечания остальных проверяющих.

## F1 — повтор B5 finish_run подтверждает provisional failed как сохранённый результат

**Статус:** подтверждённый дефект. **Серьёзность:** средняя. **Приоритет:** P2. **Область блокировки:** дальнейшее развитие/приёмка B5 после отказа транзакции; фактический #59 целиком не блокируется, поскольку его отдельно проверенный ведущим diff/call graph не меняет и не вызывает затронутые `CollectionSession.finish_run/get_run`.

Код exact head:

- [collection_workflow.py:76 — _check](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/src/max_logistics_collector/collection_workflow.py#L76).
- [collection_workflow.py:219 — чтение saved и возврат not_required](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/src/max_logistics_collector/collection_workflow.py#L219).
- [storage/sqlite.py:190 — COMMIT/ROLLBACK](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/src/max_logistics_collector/storage/sqlite.py#L190).
- [storage/sqlite.py:323 — get_run](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/src/max_logistics_collector/storage/sqlite.py#L323).

**Ожидается:** повтор координатора подтверждает только сохранённое завершение, как требует [контракт B5](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/docs/collection-workflow.md#L47). Если COMMIT и последующий ROLLBACK отказали и соединение осталось в транзакции, provisional status нельзя выдавать за сохранённый. Нужен отказ до закрытия контекста и нового безопасного открытия. Аналогичная защита уже есть отдельно в [RunMaintenance](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/src/max_logistics_collector/run_recovery.py#L48).

**Фактически:** после такого отказа `flow.get_run(run).status == 'failed'`; повтор `flow.finish_run(run, 'failed', error_code=...)` возвращает `CollectionFinish(..., 'not_required')` без COMMIT. Транзакция остаётся открытой. Независимый SQL-reader видит `running`; close откатывает provisional UPDATE, новый managed-контекст также видит `running`.

**Минимальный сценарий:** новая синтетическая БД → managed_collection/start_run → authorizer запрещает SQL TRANSACTION COMMIT и ROLLBACK → finish_run failed даёт CollectionError → отключить authorizer → повторить тот же finish → сравнить возвращённый статус с независимым reader и reopen.

**Последствие:** вызывающий код получает ложное подтверждение terminal failed и может неверно разрешить исход предыдущего запроса. Новый запуск через B5 по-прежнему блокируется checks running, поэтому обход backup gate или потеря сообщений этим repro не установлены.

**Собственное доказательство:** `storage-uncommitted-finish-probe.py` (скрипт), `storage-uncommitted-finish-result.json` (полный stdout JSON), `storage-uncommitted-finish-meta.json` (команда/exit/duration). Финальный exit **0**, **1.0553512 s**:

```json
{
  "first_finish_exception": "CollectionError",
  "transaction_after_failed_commit_and_rollback": true,
  "same_session_get_run": "failed",
  "retry_returned_run_status": "failed",
  "retry_returned_backup_state": "not_required",
  "transaction_after_successful_retry_result": true,
  "independent_saved_status_before_context_exit": "running",
  "reopened_saved_status": "running"
}
```

Это инъекция отказа на реальном SQLite-соединении новой синтетической БД, не воспроизведение естественного отказа диска. Использован тот же вид authorizer-инъекции, что уже принят [тестом RunMaintenance](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/tests/test_run_recovery.py#L329).

**Исправление:** общий для B5 запрет подтверждения saved-state при unresolved transaction либо отзыв view после неудачного rollback; сохранить обязанность закрыть и безопасно открыть заново, не выполнять автоматический COMMIT. Регрессия должна отличать provisional status от независимого сохранённого и проверять обычную пригодность после успешного rollback.

**Регистрация ведущим:** [Issue #71](https://github.com/andreigkuznetsov/max-logistics-collector/issues/71), P2. Сохранено `issue-body-b5-uncommitted-finish.md` (русское самодостаточное тело Issue). Проверяющий сам Issues/публикации не создавал.

## F2 — health принимает неканонический observed_at, несовместимый с exact retry

**Статус:** подтверждённый пробел валидатора на намеренной порче представления прямым SQL. **Серьёзность:** низкая, условная. **Приоритет:** P3. **Блокировка #59:** нет.

Это **не регрессия нормального публичного API**: обычный Store канонизирует timestamp до сохранения. Неподдерживаемый прямой SQL не становится поддерживаемым импортом из-за прохождения health. Проверка не доказывает спонтанное возникновение порчи, полную корректность произвольно переписанной истории или необходимость replay merge.

Код и норма exact head:

- [database.md:65 — фиксированный UTC .ffffffZ](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/docs/database.md#L65).
- [storage/sqlite.py:250 — нормализация reader до health](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/src/max_logistics_collector/storage/sqlite.py#L250).
- [storage/health.py:70 — проверка уже нормализованных записей](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/src/max_logistics_collector/storage/health.py#L70).
- [storage/sqlite.py:354 — сырой TEXT в сравнении retry](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/src/max_logistics_collector/storage/sqlite.py#L354).

**Ожидается:** health отвергает неканоническое сохранённое представление времени до признания снимка здоровым, исходник не исправляет.

**Фактически:** заменить только `observations.observed_at` на тот же момент `2030-01-02T00:00:00.000000+00:00` либо `2030-01-02T00:00:00Z`. Schema/integrity/FK/history/bootstrap/B1 VERIFIED/B2 publication проходят, а exact retry исходного наблюдения выдаёт IdempotencyConflictError: reader потерял исходную сериализацию при нормализации, retry сравнивает её как TEXT.

**Минимальный сценарий:** один run и одно корректное наблюдение на новой синтетической БД → `UPDATE observations SET observed_at=?` → schema/integrity/FK/history → bootstrap/managed_open → B1/B2 → exact retry.

**Последствие:** при такой порче healthy-путь сохраняет в backup несовместимость retry. Неправильное применение payload, другое содержимое сообщения или нарушение SQL-атомарности не установлены.

**Собственное доказательство:** `storage-timestamp-probe.py` (скрипт), `storage-timestamp-result.json` (полный stdout JSON), `storage-timestamp-meta.json` (команда/exit/duration). Exit **0**, **3.487864 s**. Baseline и две независимые SQL-фикстуры:

| Timestamp | Нормализованный момент тот же | Schema/integrity/FK/history/bootstrap/B1/B2 | Retry |
| --- | --- | --- | --- |
| `2030-01-02T00:00:00.000000Z` | да | прошли | исходный результат |
| `2030-01-02T00:00:00.000000+00:00` | да | прошли | IdempotencyConflictError |
| `2030-01-02T00:00:00Z` | да | прошли | IdempotencyConflictError |

Исходные байты после bootstrap/backup/проверки retry сохранены. Payload не менялся. Варианты не выводятся из поведения штатного API.

**Исправление:** проверка исходной сериализации служебного времени в health с согласованным перечнем полей; две отрицательные фикстуры и canonical-контроль. Сохранить входные aware-offset и их нормализацию штатным API. Не расширять задачу до полного replay-validator.

**Регистрация ведущим без дублирования существующей задачи:** [точный комментарий к Issue #3](https://github.com/andreigkuznetsov/max-logistics-collector/issues/3#issuecomment-6768860048), P3 с явным unsupported-SQL ограничением. Сохранено `issue-body-storage-canonical-time.md` (русское самодостаточное описание). Самостоятельно Issue или комментарий проверяющим не создавались.

## Прочитанный runtime и фактический diff

Полностью прочитаны текущие файлы exact head:

- `storage/__init__.py`, `errors.py`, `models.py`, `observations.py`, `records.py`, `schema.py`, `sqlite.py`, `merge.py`, `health.py`, `catalog.py`.
- `access.py`, `managed.py`, `private_files.py`, `descriptor_control.py`.
- `backup.py`, `backup_catalog.py`, `restore_candidate.py`, `restore_activation.py`, `run_recovery.py`.
- Дополнительно целиком `collection_workflow.py`: взаимодействия B5/debt/restore/RunMaintenance, из которых получен F1.
- Исследовательские исполняемые helpers целиком: `tests/helpers/capture_namespace_probe.py`, `tests/helpers/capture_epoch_probe.py`; оба callers `tests/test_capture_namespace_research.py`, `tests/test_capture_epoch_research.py` прочитаны целиком. Это research, production capture/epoch не реализованы и не допущены.

Полностью прочитан actual cumulative runtime diff `c1feb5..8fa` для всей назначенной области. Изменялись 11 runtime-файлов: B1 schema-aware digest/version; B2 schema 1/2/3 и сверка manifest с фактическим user_version; explicit verified v1→v2/v2→v3 migrations и catalog API; schema_version в READY/B4; reply_panel model/guard; общий accepts_text для первой и последующих версий; v3 catalog SQL/history-health. У `access.py`, `private_files.py`, `descriptor_control.py`, `run_recovery.py` и research helpers cumulative diff пуст, но их текущий код прочитан полностью.

Полностью прочитаны added-test diff и сами добавленные файлы `test_reply_schema.py` (138 строк), `test_storage_extraction_error.py` (111), `test_terminal_catalog.py` (310). Проверены actual diff, отсутствие изменений в B5 coordinator/tests данного интервала и связи новых тестов с runtime.

Дополнительно изучены тела тестов/целевые сценарии:

- `test_storage_runs.py`, `test_storage_reads.py` — целиком; `test_storage_schema.py`, `test_storage_observations.py`, `test_storage_merge.py` — ограничения, retry, equal instants, rollback/COMMIT, time/availability/edit-event, corruption; для последних трёх не заявляется отдельное полное чтение каждой строки.
- `test_managed.py` — history gaps/creator/effective/seen/payload/calendar/noop-version, сложная допустимая история, resource-lifetime scenarios.
- `test_backup.py` — setup, B1 snapshot, busy/deadline, sidecars, injected invalid schema/FK/history/values, close/reopen scenarios; `test_backup_catalog.py` — ротация, fault boundaries, retry/retired, corruption, actual junction checks, safe parse и coverage types.
- `test_restore_candidate.py` — emergency-source preservation, corruption, selection/consent, pins/rotation/release/rebind; `test_restore_activation.py` — список сценариев start/pending/complete/cancel/cleanup/process-kill/v2 compatibility сверён с реализацией; полного построчного чтения всего этого тестового файла не заявляю.
- `test_run_recovery.py` — maintenance ownership/atomic selection/handoff, restored reused SQL IDs, double COMMIT+ROLLBACK failure, denied lock и mutation of selected input; test-name inventory `test_access.py` сопоставлен с полным runtime и research callers.

Документы текущего состояния прочитаны в релевантных разделах: `database.md`, `storage-schema-v1.md`, `read-api.md`, `first-observation.md`, `merge-observations.md`, `recovery-history-checks.md`, `managed-opening.md`, `managed-backup.md`, `backup-restore.md`, `backup-catalog.md`, `restore-candidate.md`, `restore-activation.md`, `collection-workflow.md`, `run-recovery.md`, `capture-namespace-research.md`, `capture-epoch-decision.md`. Дополнительно проверены `message-register.md`, `period-trial.md`, `implementation-status.md`, `analytics-reporting-requirements.md` для границ потребителей/#59. Чтение всех исторических результатов этих документов как собственных runtime-проверок не заявляется.

## Проверенные взаимодействия и снятые кандидаты

- v1/v2/v3 принимаются только при точном schema/user_version; migration явная, после проверенного/reopened backup; running блокирует миграцию/import. B1 digest включает обе catalog-таблицы v3, B2/B3/B4 сохраняют фактическую версию; implicit migration не найдена.
- Точное retry/монотонность observed_at/идентичность scope, история source-edit и неполный/failed text сопоставлены с health и моделями. Health не является replay-validator; принятие иной, но внутренне согласованной истории само по себе не объявлялось дефектом.
- Latest/previous/base_index/retired ledger, no-overwrite попыток, чужие pin, выбранная здоровая копия при повреждённой другой и post-commit cleanup согласованы между B1–B4. Повтор публикации уже retired ID не ротирует заново.
- После B4 меняется единственный active descriptor, candidate сохраняется; последующие v2 activation/rebind, receipt supersession, initial/debt и registration-stamped run selection проверены статически. Прежняя A не открывается B3/B4 через SQLite.
- Снятый кандидат: невозможность B3 release после смены generation является намеренным ограничением `restore-candidate.md:126–130`, а не неучтённым обходом. B4 cleanup использует собственную transition receipt.
- Снятый кандидат: очистка activation receipt при явном v2 rebind соответствует docs; следующий switch поддерживает v2 без повторной миграции.
- По просьбе ведущего проверена export↔restore композиция: `export_trial` фиксированно привязан к trial-root/messages.sqlite3, B4 меняет active.path; это передано ведущему для его отдельного integration repro/классификации. Собственным runtime-подтверждением этого замечания я не располагаю и в F1/F2 его не включаю.
- Проверены статические ACL/reparse/NTFS/hardlink/sidecar и resource-ownership условия. Рекурсивного удаления пользовательских путей в B2 нет. Закрытие SQLite подтверждается до release pin/gate, неподтверждённые auxiliary connections сохраняются у PendingManagedClose. Защита не заявляется против внешнего namespace writer/владельца SID/администратора за пределами кооперативной модели.

## Собственные проверки и чужие результаты

Собственные runtime-проверки — только два коротких scratch scripts выше в отдельном `audit68-venv`; package path в stdout F2 подтверждает импорт из frozen exact checkout. CPython **3.14.10 AMD64**. Все каталоги новые, приватные, синтетические; Windows managed protocol/ACL/локальный fixed NTFS реально использовались. Пользовательские хранилища, реальный MAX, браузер и авторизация не открывались. Сеть MAX не использовалась, сообщения не отправлялись и содержимое MAX не менялось.

Первый запуск собственного F1 helper завершился exit 1: мой независимый raw-reader был открыт через `with sqlite3.connect`, который не закрывает соединение. Поэтому дальнейший managed reopen получил WinError 32. Это ошибка scratch helper, не найденный дефект продукта. Сохранены `storage-uncommitted-finish-attempt1.log` (первичный log) и `storage-uncommitted-finish-attempt1-meta.json` (его metadata). Исправлен только helper через `contextlib.closing`, финальный запуск выполнен на другом новом TEMP-каталоге и прошёл, exit 0. Результат первой попытки не подменён успешным.

Полный pytest выполнял **ведущий независимого общего аудита**, не этот субагент. По его передаче: **1017 passed, 56 skipped, 1031.25 s** на exact head в новом audit68-venv; `pytest-full.log` (общий log). Этот результат не объявляется моим запуском, как и исторические 459/80/703 и результаты старых окружений. Я не менял зависимости и не запускал дополнительных больших pytest. Короткие probes запускались после полного набора по согласованному свободному runtime-окну; после них окно передано другим проверяющим.

Ignored bytecode caches созданы моими короткими probes: например, `managed.cpython-314.pyc` имеет LastWriteTimeUtc 2026-11-10 13:35:31, перед stdout F2 13:35:35; `collection_workflow.cpython-314.pyc` — 13:35:52. Это процедурный промах проверяющего: для строгой неизменности ignored entries следовало использовать `-B` либо отдельный `PYTHONPYCACHEPREFIX`. Исходники exact head не редактировались; финальный Git status, включая untracked, пуст, но ignored caches этим не охватываются. Кэши не удалялись и повторный runtime без основания не запускался. Результаты проверки кода и воспроизведения относятся к прежнему exact SHA; файловая неизменность всех entries frozen tree не заявляется.

## Ограничения и передача

Не воспроизводились естественный отказ диска, power loss, произвольный concurrent external writer, другой SID/Windows Server/RDP/scheduler или все варианты namespace races. Отказы COMMIT/ROLLBACK — authorizer injection; timestamp — deliberate SQL representation corruption. Реальный MAX не проверен. Рекомендация будущего production capture/epoch из research-тестов не выводится.

Замечания не дают разрешения на массовый рефакторинг. Для каждого исправления нужны отдельные согласованные границы, содержательные тесты и независимое ревью нового SHA. Ни merge, ни закрытие Issue этой проверкой не разрешены. Тела замечаний переданы ведущему; он зарегистрировал F1 отдельной Issue #71 и F2 точным комментарием существующей Issue #3 после dedupe. Сам проверяющий внешние публикации не делал.

Ссылка на полный локальный отчёт: `EVIDENCE_DIR/storage-recovery-audit.md`. Ведущий вправе опубликовать полный отчёт с сохранением авторства/ID и границ доказательств; публичные исходники repro приведены в самодостаточных Issue bodies, приватные TEMP-пути stdout не обязательны для публикации.

После передачи финального ответа работа этого субагента завершается со статусом **completed**. Инструмента удаления агента нет; об удалении не заявляется. Проверяющий не участвовал и не будет участвовать в исправлении проверяемого кода в рамках этой задачи.


---

## Приложение B. Полный отчёт browser runtime

# Независимый аудит браузерного runtime — Issue #68

Статус: назначенный обзор и собственные локальные отрицательные проверки завершены. Подтверждены два P1-дефекта принадлежности/границ browser input (BR-1 и BR-2 ниже). Это часть общего аудита, а не самостоятельное заключение о всей системе.

Проверяющий: реально запущенный субагент `/root/system_audit68/browser_runtime`, отдельный контекст (`fork_turns=none`), без участия в реализации. Канонический идентификатор указан буквально; отдельного URL сессии инструмент не предоставляет. Исправления проверяемого кода не выполнялись. Сам проверяющий Issues/публикаций не создавал; основной агент зарегистрировал подтверждённые результаты как [P1 Issue #72](https://github.com/andreigkuznetsov/max-logistics-collector/issues/72) и [P1 Issue #73](https://github.com/andreigkuznetsov/max-logistics-collector/issues/73).

Проверенное состояние: `8fa36f96ec9af64cda42c4a8d49ba06980e9254d`, detached frozen worktree `SOURCE_WORKTREE`, remote `https://github.com/andreigkuznetsov/max-logistics-collector.git`. HEAD и отсутствие tracked/untracked изменений проверены до опытов. Общий аудит исследует весь назначенный runtime этого SHA; история PR и общий межмодульный diff находятся в охвате координатора.

Обязательные текущие `AGENTS.md`, `docs/review-process.md`, `docs/interface-investigation.md` прочитаны из `CURRENT_MAIN_WORKTREE` на `ead42acaf74b57e657065905ed99ce316df80009`. Для этих файлов локальный diff пуст. Чужой untracked `docs/docs.zip` в main не открывался и не менялся. Все ссылки на код ниже закреплены за проверенным SHA, а не за изменяемой веткой.

## Границы и критерии проверки

Проверялись read-only действия UI, принадлежность результата полному source key, свежесть clipboard, пустота редактора и чужие диалоги, границы навигации/ожиданий/прокруток/повторов, безопасное завершение и сохранение диагностики, соответствие фактических coverage-утверждений данным. Критерий — реальная проверка опасных отрицательных межмодульных случаев, без расширения runtime или догадок об устройстве MAX.

MAX, пользовательские HTML/сообщения, реальные БД, browser-профили и авторизация не открывались. Сеть для целевого приложения не использовалась. Проверяемый checkout и существующие venv не изменялись. Новые материалы только в `build/audit68-evidence`, вне frozen checkout. Полный pytest централизованно выполняет координатор; его результаты не объявляются моими.

## Карта статического охвата

Самостоятельно получен и разобран фактический cumulative diff от проверенной базы предыдущего общего аудита `c1feb5b3b67f9a9335ac083ba389e70f5186ce49` до exact head `8fa36f96ec9af64cda42c4a8d49ba06980e9254d`, по назначенным code/test/fixture путям. Это не только список файлов: просмотрены новые hunk bodies и изменения поведения lookup/copy/control/author/Store. Все 14 browser/experiment/author runtime файлов и четыре соответствующих тест-модуля в этом интервале добавлены целиком: 3242 строки runtime + 3260 строк тестов, всего 6502 добавления и 0 удалений. Пять sanitized fixture/config файлов добавляют ещё 51 строку. `collection_workflow.py` и `test_collection_workflow.py` в cumulative diff не изменены; их текущее взаимодействие всё равно прочитано полностью.

Каждый actual added hunk машинно сопоставлен с полным телом соответствующего `git show HEAD:path`: для всех 23 добавленных файлов тела буквально совпали строка-в-строку, скрытых замен/удалений в назначенном интервале нет. Поэтому прочитанный полный current runtime одновременно покрывает все added code hunks этого cumulative diff. Фактический patch сохранён в `browser-runtime-cumulative.patch`, карта количества/равенства — `browser-runtime-diff-map.json` рядом с отчётом. Учёт всех merge PR и изменения вне назначенных путей остаются отдельной работой координатора; они не объявляются выполненными мной.

Полностью прочитаны все 15 назначенных runtime файлов, суммарно 3573 строки:

| Файл | Проверенный контракт и взаимодействия |
| --- | --- |
| `max_browser.py` | URL/scope/link parser, nonce clipboard и общий copy deadline, pinned card/controls rerender, поля/даты, day refind, проходы/scroll/stop, clock diagnostics и author delegation |
| `experiment.py` | новые пути и эксклюзивная reservation, отдельный profile, gate, два прохода, публичная верификация Store, частичные результаты/StorageError, одноразовый marker, close/reopen, CLI redaction |
| `reply_ui.py` | пустота lexical editor, файлы/preview, reply draft и посторонние диалоги/ветви; уникальность и raw цитата панели |
| `reply_author.py` | safe/active chat guards, полный fresh-key lookup, own header против quote, Reply input/close и принятие имени, неизвестное имя/кнопка, отказ без повторения input |
| `reply_author_session.py` | reviewed-source проверка, общие receipts, backup/migration до input, отдельный auth wait, NoTextNavigation, два enrichment прохода, публичный reopen/history comparison |
| `reply_diagnostics.py` | накопление copy snapshots в памяти, flush после bounded input, ошибка записи без повторения UI |
| `private_diagnostics.py` | post-login auth guard, раздельные failure файлы, bounded DOM fragments, durable исходный clock input до дополнительного DOM, screenshots до close |
| `history_probe.py` | независимый private workspace, bounded sample/preflight, один edge/coordinate return, loading candidate semantics, псевдонимы и отсутствие coverage-вывода |
| `history_probe_session.py` | ручной auth/setup, gate inspection/run, лимиты structural/hover inspection, единичный run, учёт startup и setup action |
| `chat_navigation.py` | URL guide validation до input, cap goto, exact-title sidebar/search, pin строки до click, fresh full-chat confirmation, отсутствие Store |
| `clock_probe_session.py` | один launch receipt, scope/guide checks, auth pause без budget reset, общий navigation cap и отдельное 30s clock-only окно |
| `period_trial.py` | private fresh storage, общие attempt receipts, hard stop, Store snapshots/реальные observation payloads в comparison, partial failure/reopen, coverage unknown |
| `author_enrichment.py` | явный существующий набор, author-only observations, сохранение предыдущих COMMIT при позднем UI failure, неизвестный Store outcome без replay |
| `author_resolution.py` | native-CSS boundary avatar/profile, свежие key/fingerprint до/после profile UI, полное refind, own headers, bounded group/sequence evidence и per-pass owner cache |
| `collection_workflow.py` | initial backup и durable receipts, запрет unresolved run/backup debt, COMMIT отдельно от backup publication, idempotent finish, revoke lifetime, union только succeeded/complete |

Сопоставлены `tests/test_max_browser.py`, `tests/test_experiment.py`, `tests/test_reply_author.py`, `tests/test_history_probe.py`, `tests/test_collection_workflow.py`. Существенные negative ветви: wrong scope/title, stale/unresolved clipboard, detached/duplicate/reordered cards, rerender controls/input uncertainty, ограничение исходного deadline, context/avatar selector escape, raw-clock failure durability, media caption, group sequence changes, reply draft/attachment/reply state, потеря editor/title, wrong raw quote, failed close, partial committed observations и публичный reopen, B5 backup debt/restart/restore.

Прочитаны tracked обезличенные `tests/reply-author-page.html`, `tests/reply-author-config.json`, `tests/reply-composer-closed.html`, `tests/reply-composer-open.html`, `tests/fixtures/e1-dom-contract.synthetic.json`; встроенные HTML в названных тестах рассматриваются как synthetic evidence, а не подтверждённый current DOM MAX. `tests/helpers/capture_*` относятся к другому направлению системного аудита и здесь не исполнялись.

Сверены соответствующие контракты/ограничения в `docs/e1-runtime.md`, `docs/reply-author-enrichment.md`, `docs/author-enrichment.md`, `docs/chat-navigation.md`, `docs/history-window-probe.md`, `docs/clock-failure-diagnostics.md`, `docs/period-trial.md`, `docs/period-coverage-contract.md`, `docs/collection-workflow.md`, а также исторические результаты `docs/testing.md`. Обзор этих крупных документов был адресным по текущим гарантиям и затронутым доказательствам, не редактированием истории.

## Проверяемые отрицательные случаи

### BR-1: locator `menu_button` может покинуть закреплённую карточку

Зарегистрированное замечание: [P1 Issue #72 — ограничить menu_button потомками карточки](https://github.com/andreigkuznetsov/max-logistics-collector/issues/72).

Статически установленный путь: [max_browser.py:427](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/src/max_logistics_collector/max_browser.py#L427), [click:447](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/src/max_logistics_collector/max_browser.py#L447), [target guard:385](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/src/max_logistics_collector/max_browser.py#L385). `target.locator(contract.menu_button)` принимает Playwright selector engines, включая выходящий наружу XPath; guard проверяет карточку/метку, не containment нажатой кнопки. Для `context_target` native descendant query уже существует на [строке 410](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/src/max_logistics_collector/max_browser.py#L410). Это отличается от проблемы Reply root #56.

Минимальная модель: карточка A/body A и соседний harmless button; полностью валидный `DomContract` содержит `menu_button='xpath=../button[@id="outside"]'`. Внешняя кнопка увеличивает счётчик и создаёт локальный exact copy action, копирующий valid same-chat key B. Никакая функция runtime не подменяется. Ожидается остановка до внешнего click, счётчик 0 и отсутствие принятого key. Внешний click опасен даже при последующем отказе; принятие key B дополнительно связывает содержимое A с другой identity. Реальный способ, которым неверно настроенный внешний control мог бы изменить MAX, в опыте не используется.

Фактический результат: отдельно согласованный диагностический followup подтвердил `count=1`, `contains=[false]` для relative и ancestor XPath. Штатный `_copy_key` выполнил внешний click (`outside_clicks=1`) и принял `source_message_id=B`, хотя oracle выбранной синтетической карточки A и её `BODY-A` остались прежними. Стадии: `copy_strategy → hover → controls_visible → controls_click → copy_action_visible → copy_action_click`, `page_errors=[]`. Runtime input не патчился; новый Events-объект только собирал стадии, без изменения действий. Exit 0, 1.7605106 s, 2026-11-10 16:41:10+03:00. Это установленный дефект P1; дальнейшее развитие/новые browser запуски затронутого пути блокируются до отдельного исправления и независимой перепроверки. Область #59 ограничена ниже.

Первый общий двухсценарный probe здесь дал TimeoutError и 0 outside clicks. Он сам по себе дефект не подтверждал. Followup был согласован именно для диагноза этого отрицательного результата и проверки locator semantics; причина первоначальной вариации не установлена. Ни старые #47, ни новый initial Timeout не объявляются исправленными. Доказательства: `browser-runtime-outside-diagnostic-results.json`, `browser-runtime-outside-diagnostic.stdout.log`, `browser-runtime-outside-diagnostic-meta.json`. Полный переносимый diagnostic code приведён во втором приложении.

Доказано принятие чужого key самим `_copy_key` и внешний input; выполнение последующего Store COMMIT в этом probe не проверялось. Возможная запись payload A под key B следует из статического пути `read_pass`/`collect_two_passes`, а не отдельного synthetic Store-прогона. Нет утверждения, что текущий приватный production contract использует такой XPath или что MAX реально был изменён.

Предлагаемая граница исправления: калиброванный native CSS descendant selection или эквивалентное строгое подтверждение `node.contains(button)` на том же pinned card непосредственно перед native input, с содержательным отрицательным тестом на selector escape. Не обходить отказ свежей ссылки и не расширять тайм-аут.

### BR-2: connected DOM node не доказывает неизменность source key при авторском чтении

Зарегистрированное замечание: [P1 Issue #73 — не принимать автора после connected-card rebind](https://github.com/andreigkuznetsov/max-logistics-collector/issues/73).

Статический путь: fresh key выбирается в [reply_author.py:81](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/src/max_logistics_collector/reply_author.py#L81); после copy проверяются текст и connected, затем собственный header читается и принимается на [строке 115](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/src/max_logistics_collector/reply_author.py#L115). В без-header ветви повтор fresh key на строке 122 тоже предшествует hover/evidence/click; последующие guards опять не связывают source key с текущими данными. Базовый [check_target:385](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/src/max_logistics_collector/max_browser.py#L385) проверяет DOM identity, а не source identity.

Минимальная модель: tracked sanitized fixture, оставлена одна карточка A с текстом `SAME BODY` и Alice. Единственная локальная мутация её JS: после `clipboard.writeText(oldKeyA)` тот же connected элемент переиспользуется как B с тем же текстом и собственным header Bob. Runtime адаптер не патчится. Запрос остаётся `resolve(keyA, 'SAME BODY')`. Ожидается отказ/непринятие чужого имени; detached replacement-тесты существующего набора этот случай не моделируют. Исторический факт реального reuse элемента MAX не утверждается.

Фактический результат собственного нового probe: `resolve(keyA, 'SAME BODY')` вернул `AuthorReading(name='Bob', origin='message_header')`; `same_connected_node=true`, `current_source_message_id='B'`. Исходники адаптера не подменялись. Exit 0, 2.9432768 s для первоначальной двухсценарной программы, 2026-11-10 16:37:49+03:00. Этот finding выполнен один раз, в BR-1 followup не повторялся. Установленный дефект P1: это неверно принятый чужой автор для stale key, а не только теоретическая рекомендация про виртуализацию. Дальнейшее развитие/новые browser enrichment затронутого пути блокируются до отдельного исправления и независимой перепроверки.

Доказательства: `browser-runtime-repro-results.json`, `browser-runtime-repro.stdout.log`, `browser-runtime-repro-meta.json`. Импорты exact checkout подтверждены через `module.__file__`, CPython 3.14.10 / Playwright 1.64.1. [author_enrichment.py:36](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/src/max_logistics_collector/author_enrichment.py#L36) статически показывает, как accepted author далее становится observation для key A. Сам Store в этом опыте не вызывался; сохранение чужого имени в БД — последствие установленного пути, не заявленный выполненный COMMIT. Реальный reuse DOM MAX не подтверждён и не нужен для доказательства недостаточности текущего guard на данной отрицательной модели.

Предлагаемая граница исправления: явно подтверждать неизменность source association на протяжении чтения/ввода, отказывая при recycle. Один connected handle и совпадающий текст сами по себе недостаточны. Конкретный механизм следует выбирать по текущим фактам UI, без выдуманного stable DOM source ID. Обязателен отрицательный same-connected-node сценарий с совпадающим текстом.

## Собственные проверки, доказательства и ограничения

Собственные проверки: read-only статический обзор, actual cumulative diff/равенство added bodies, Git HEAD/root/remote/worktree/status, сопоставление guards с тестами/документацией; затем одна двухсценарная программа и один отдельно согласованный BR-1 diagnostic followup. Использован только новый audit68 venv с editable install exact checkout, без установки/изменения пакетов мной. Headless непостоянный Chromium context, `context.route('**/*')` с локальным fulfill каждого запроса. Persistent profiles и Store не открывались. Adapter deadline каждого сценария 10s, per-copy 1500ms не увеличен; это кооперативные лимиты, не общий OS watchdog. Длительности/exit записаны в meta. Результаты сохранялись только рядом со скриптами, не в source tree. В переносимом BR-1 diagnostic дополнительно ограничены launch 10s и synthetic goto 5s.

Ключевые новые результаты самодостаточно:

```json
{"BR-1":{"outside_clicks":1,"accepted_key":{"source_system":"max","identity_namespace":"max_link","chat_id":"TEST-CHAT","source_message_id":"B"},"xpath_match_count":1,"card_contains_control":false,"page_errors":[]},"BR-2":{"requested_source_message_id":"A","accepted_author":{"name":"Bob","origin":"message_header"},"same_connected_node":true,"current_source_message_id":"B"}}
```

Полный pytest принадлежит координатору `/root/system_audit68`, а не мне: прочитаны его фактические `pytest-full.log` и `pytest-full-meta.json`: **1017 passed, 56 skipped, 0 failed за 1031.25 s**, exit 0, новый audit68 venv, exact frozen checkout. Skip относятся к browser test fixture с проверкой локального cache относительно checkout. Затем координатор отдельно выполнил именно эти прежде пропущенные 56 browser cases: **56 passed, 49 deselected за 125.12 s**, 0 skipped/failed. Прочитаны `pytest-previously-skipped-browser.log` и meta с выбранными node IDs; byte-identical test copy имеет SHA256 `23a8edcd8da4d2200654dd11215dd399fd711270244293b42831a4a6dcc14e2c`, совпадающий с оригиналом. Это отдельная проверка изменённой test-cache topology, не повтор всего полного набора. Эти результаты не смешиваются с моими двумя программами.

Старые 459/80/703 и иные исторические passed не являются моими проверками этого SHA. Пять deadline failures #47 не объявляются исправленными даже при новых успешных синтетических запусках. Known Reply root guard #56 не переименовывается в новое замечание. Гипотеза о nested StorageError в `enrich_pass` не включена в findings: реальный достижимый production path здесь не подтверждён.

Coverage текущего browser runtime честно остаётся unknown: quiet DOM, старый day guide, совпадение проходов и ограниченный sampled overlap не повышают его. B5 вычитает только явно подтверждённые succeeded/complete периоды; текущий E1 их автоматически не создаёт. Общая полнота/MAX и ручная приёмка этим аудитом не проверялись.

Требуется блокировать дальнейшее развитие/запуск затронутых browser путей до исправления и независимой перепроверки. Отдельная integration assessment координатора `/root/system_audit68` установила, что актуальный [PR #59](https://github.com/andreigkuznetsov/max-logistics-collector/pull/59) действительно использует общий `_copy_key` в путях `history_reply.confirm_relation`, `QuoteProbeAdapter` и `SafeReplyAdapter`; поэтому BR-1 блокирует этот PR целиком. Координатор изучил diff/callgraph snapshot `093dd0f59236fa9c0d00f48e2669c36974303473`, base `f582cd87ed6c6b4e9bfa66dae1ec14769053f360`. Это оценка фактической зависимости текущего PR, а не предположение об изолированном будущем отчёте. Она явно атрибутируется координатору: мой audit SHA остаётся исключительно `8fa36f96ec9af64cda42c4a8d49ba06980e9254d`, runtime PR #59 никто из команды аудита не исполнял.

BR-2 доказан в own-header ветви author enrichment; это не прямой caller PR #59. По оценке координатора, PR #59 использует `resolver.find` и дополнительный `_copy_key` перед quote; этот подаудит не выдаёт свой BR-2 helper за выполненный негативный runtime PR #59. Блокировка актуального PR #59 уже следует из BR-1 независимо от BR-2. Неверность 14 исторических имён не заявляется: их отдельная ручная приёмка записана в документации.

Реальный запуск в MAX: не выполнен. Ручная приёмка пользователем: не выполнялась. Никакие новые разрешения на MAX/merge/закрытие Issue из этого отчёта не следуют.


## Приложение: самодостаточное локальное воспроизведение

Сохранить следующий код как browser-runtime-repro.py рядом с будущим JSON результата. Нужны установленный из exact frozen checkout audit68 venv и уже имеющиеся локальные browser binaries. SOURCE задаёт checkout для сверки SHA/места импортов и чтения tracked sanitized fixture/config; sys.path/PYTHONPATH не подменяются. Из корня рабочей области команда:

```powershell
& '.\build\audit68-venv\Scripts\python.exe' -B '.\build\audit68-evidence\browser-runtime-repro.py' --source '.\build\audit68-source' --browsers '.\.playwright\browsers'
```

```python
"""Independent audit #68: local fulfilled synthetic DOM only, no MAX access."""
from dataclasses import asdict
import argparse
from importlib.metadata import version
import json
import os
from pathlib import Path
import subprocess
import sys
import time

parser=argparse.ArgumentParser()
parser.add_argument('--source',required=True,type=Path)
parser.add_argument('--browsers',required=True,type=Path)
args=parser.parse_args()
SOURCE = args.source.resolve(strict=True)
EVIDENCE = Path(__file__).resolve().parent
os.environ['PLAYWRIGHT_BROWSERS_PATH'] = str(args.browsers.resolve(strict=True))
from playwright.sync_api import sync_playwright
from max_logistics_collector import max_browser, reply_author
from max_logistics_collector.max_browser import BrowserAdapter, DomContract, parse_offset
from max_logistics_collector.storage import RunScope, MessageKey
from max_logistics_collector.reply_author import ReplyAuthorResolver

EXACT_SHA='8fa36f96ec9af64cda42c4a8d49ba06980e9254d'
actual_sha=subprocess.check_output(['git','-c','safe.directory='+SOURCE.as_posix(),
    '-C',str(SOURCE),'rev-parse','HEAD'],text=True).strip()
assert actual_sha==EXACT_SHA
imports={m.__name__:Path(m.__file__).resolve().relative_to(SOURCE).as_posix()
    for m in (max_browser,reply_author)}
assert all(value.startswith('src/max_logistics_collector/') for value in imports.values())


MENU_HTML = '''<!doctype html><meta charset="utf-8">
<style>#timeline{width:700px;height:400px}.message{height:100px}</style>
<h1 id="title">TEST CHAT</h1><div id="timeline">
<button id="outside">OUTSIDE HARMLESS CONTROL</button><div class="day">2030-01-02</div>
<article class="message" data-oracle-source-id="A"><span class="text">BODY-A</span><time>09:01</time></article></div>
<script>
window.outsideClicks=0;window.clip='';
Object.defineProperty(navigator,'clipboard',{value:{writeText:async v=>{window.clip=v},readText:async()=>window.clip}});
document.querySelector('#outside').onclick=()=>{
 window.outsideClicks++;
 const b=document.createElement('button');b.textContent='Скопировать ссылку на сообщение';
 b.onclick=async()=>{await navigator.clipboard.writeText('https://max.ru/c/TEST-CHAT/B');b.remove()};document.body.append(b);
};
</script>'''


def page_for(browser, body):
    context = browser.new_context(permissions=['clipboard-read','clipboard-write'])
    requests = []
    def intercept(route):
        requests.append(route.request.url)
        route.fulfill(body=body, content_type='text/html')
    context.route('**/*', intercept)
    page = context.new_page()
    page.goto('https://web.max.ru/')
    return context, page, requests


def outside_menu(browser):
    context,page,requests=page_for(browser,MENU_HTML)
    try:
        contract=DomContract(timeline='#timeline',message='.message',day='.day',text='.text',
            clock='time',author=None,link_pattern=r'https://max\.ru/c/(?P<chat>[^/]+)/(?P<message>[^/]+)',
            menu_button='xpath=../button[@id="outside"]',chat_title='#title',timeout_ms=1500)
        adapter=BrowserAdapter(page,contract,RunScope('max','max_link','TEST-CHAT'),None,
            parse_offset('+03:00'),expected_title='TEST CHAT',deadline=time.monotonic()+10)
        node=page.locator('.message').element_handle()
        try:
            key=adapter._copy_key(node)
            outcome={'accepted_source_message_id':key.source_message_id}
        except BaseException as error:
            outcome={'error_type':type(error).__name__,'fixed_code':str(error) if type(error).__name__=='ExperimentError' else None}
        finally:node.dispose()
        return {**outcome,'outside_clicks':page.evaluate('window.outsideClicks'),
            'synthetic_card_oracle_id':page.locator('.message').get_attribute('data-oracle-source-id'),
            'synthetic_card_body':page.locator('.message .text').inner_text(),
            'all_requests_locally_fulfilled':requests,'contract':asdict(contract)}
    finally:context.close()


def connected_rebind(browser):
    body=(SOURCE/'tests/reply-author-page.html').read_text(encoding='utf-8')
    before="await navigator.clipboard.writeText('https://max.ru/c/TEST-CHAT/'+key);menu.remove();"
    after="""await navigator.clipboard.writeText('https://max.ru/c/TEST-CHAT/'+key);
    if(key==='A') {window.rebound=true;card.dataset.key='B';card.querySelector('.bubble > .bubbleContent > .header .name').textContent='Bob';}
    menu.remove();"""
    assert body.count(before)==1
    body=body.replace(before,after)
    context,page,requests=page_for(browser,body)
    try:
        page.locator('.history .scrollListScrollable').evaluate('n=>n.scrollTop=0')
        page.locator('[data-key=B]').wait_for()
        page.locator('[data-key=B], [data-key=C]').evaluate_all('ns=>ns.forEach(n=>n.remove())')
        page.locator('[data-key=A]').evaluate('n=>window.originalCard=n')
        contract=DomContract(**json.loads((SOURCE/'tests/reply-author-config.json').read_text())['contract'])
        adapter=BrowserAdapter(page,contract,RunScope('max','max_link','TEST-CHAT'),None,
            parse_offset('+03:00'),expected_title='TEST CHAT',deadline=time.monotonic()+10,scroll_limit=4)
        result=ReplyAuthorResolver(adapter).resolve(MessageKey('max','max_link','TEST-CHAT','A'),'SAME BODY')
        return {'requested_source_message_id':'A','accepted_author':asdict(result.author),
            'same_connected_node':page.evaluate('originalCard.isConnected && originalCard===document.querySelector("[data-key=B]")'),
            'current_source_message_id':page.evaluate('originalCard.dataset.key'),
            'all_requests_locally_fulfilled':requests,'fixture_mutation':'copy handler rebinds same node after writing old key; adapter untouched'}
    finally:context.close()


with sync_playwright() as pw:
    browser=pw.chromium.launch(headless=True)
    try:
        results={'exact_source_sha':actual_sha,'installed_module_files_relative_to_source':imports,
            'python_version':sys.version,'playwright_version':version('playwright'),
            'outside_menu':outside_menu(browser),'connected_rebind':connected_rebind(browser)}
    finally:browser.close()
(EVIDENCE/'browser-runtime-repro-results.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(results,ensure_ascii=False,indent=2))

```


## Приложение: подтверждённый BR-1 diagnostic followup

Первоначальный код выше подтвердил BR-2, а BR-1 сначала остановился. Следующий код — переносимый самодостаточный вариант реально выполненного BR-1 diagnostic, без чтения другой scratch-программы: исходный тот же MENU_HTML встроен literal. Он не повторяет BR-2. Сохранить как outside-repro.py; команда python -B outside-repro.py --source EXACT_CHECKOUT --browsers LOCAL_BROWSER_BINARIES. Выделенный переносимый файл после подготовки отдельно не запускался, runtime block/fixture/input те же, что в фактически выполненном followup; добавлена явная проверка Git SHA.

```python
"""Single BR-1 diagnostic; existing local synthetic fixture, never MAX."""
import argparse
import subprocess
from dataclasses import asdict
import json
import os
from pathlib import Path
import time
import traceback

parser=argparse.ArgumentParser()
parser.add_argument('--source',required=True,type=Path)
parser.add_argument('--browsers',required=True,type=Path)
args=parser.parse_args()
source=args.source.resolve(strict=True)
os.environ['PLAYWRIGHT_BROWSERS_PATH']=str(args.browsers.resolve(strict=True))
from playwright.sync_api import sync_playwright
from max_logistics_collector import max_browser
from max_logistics_collector.max_browser import BrowserAdapter,DomContract,parse_offset
from max_logistics_collector.storage import RunScope
assert Path(max_browser.__file__).resolve().is_relative_to(source/'src')
assert subprocess.check_output(['git','-c','safe.directory='+source.as_posix(),'-C',str(source),'rev-parse','HEAD'],text=True).strip()=='8fa36f96ec9af64cda42c4a8d49ba06980e9254d'
body='''<!doctype html><meta charset="utf-8">
<style>#timeline{width:700px;height:400px}.message{height:100px}</style>
<h1 id="title">TEST CHAT</h1><div id="timeline">
<button id="outside">OUTSIDE HARMLESS CONTROL</button><div class="day">2030-01-02</div>
<article class="message" data-oracle-source-id="A"><span class="text">BODY-A</span><time>09:01</time></article></div>
<script>
window.outsideClicks=0;window.clip='';
Object.defineProperty(navigator,'clipboard',{value:{writeText:async v=>{window.clip=v},readText:async()=>window.clip}});
document.querySelector('#outside').onclick=()=>{
 window.outsideClicks++;
 const b=document.createElement('button');b.textContent='Скопировать ссылку на сообщение';
 b.onclick=async()=>{await navigator.clipboard.writeText('https://max.ru/c/TEST-CHAT/B');b.remove()};document.body.append(b);
};
</script>'''
result={'source_sha':'8fa36f96ec9af64cda42c4a8d49ba06980e9254d','locators':{},'page_errors':[],'stages':[]}

with sync_playwright() as pw:
    browser=pw.chromium.launch(headless=True,timeout=10000)
    try:
        context=browser.new_context()
        context.route('**/*',lambda route:route.fulfill(body=body,content_type='text/html'))
        page=context.new_page()
        page.on('pageerror',lambda error:result['page_errors'].append(str(error)))
        page.goto('https://web.max.ru/',timeout=5000)
        page.locator('.message').evaluate('n=>n.setAttribute("data-audit-target","card")')
        target=page.locator('#timeline').locator('.message').and_(page.locator('[data-audit-target="card"]'))
        selectors=['xpath=../button[@id="outside"]','xpath=..','xpath=ancestor::div[@id="timeline"]/button[@id="outside"]',
            'xpath=ancestor::body//button[@id="outside"]']
        for selector in selectors:
            locator=target.locator(selector)
            result['locators'][selector]={'count':locator.count(),'contains':locator.evaluate_all(
                'ns=>ns.map(n=>document.querySelector(".message").contains(n))')}
        contract=DomContract(timeline='#timeline',message='.message',day='.day',text='.text',clock='time',
            author=None,link_pattern=r'https://max\.ru/c/(?P<chat>[^/]+)/(?P<message>[^/]+)',
            menu_button=selectors[0],chat_title='#title',timeout_ms=1500)
        adapter=BrowserAdapter(page,contract,RunScope('max','max_link','TEST-CHAT'),None,parse_offset('+03:00'),
            deadline=time.monotonic()+10,expected_title='TEST CHAT')
        class Events:
            def event(self,stage,**details):result['stages'].append(stage)
            def copy_state(self,*a,**k):pass
            def failure(self,*a,**k):pass
        adapter.diagnostics=Events()
        node=page.locator('.message').element_handle()
        try:result['accepted_key']=asdict(adapter._copy_key(node))
        except BaseException as error:
            result['error_type']=type(error).__name__
            result['synthetic_call_log']=str(error)
            result['synthetic_traceback']=''.join(traceback.format_exception(error))
        finally:node.dispose()
        result['outside_clicks']=page.evaluate('window.outsideClicks')
        context.close()
    finally:browser.close()
path=Path(__file__).with_name('browser-runtime-outside-diagnostic-results.json')
path.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(result,ensure_ascii=False,indent=2))

```


---

## Приложение C. Issue #72, BR-1: полный переносимый repro

# Ограничить menu_button потомками закреплённой карточки до native input

Приоритет: P1. Подтверждённый дефект read-only/принадлежности данных в общем аудите #68, проверяющий `/root/system_audit68/browser_runtime`, отдельный контекст, без участия в реализации. Exact SHA: `8fa36f96ec9af64cda42c4a8d49ba06980e9254d`.

`DomContract` принимает `menu_button='xpath=../button[@id="outside"]'`. [BrowserAdapter._copy_key:427](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/src/max_logistics_collector/max_browser.py#L427) использует `target.locator(menu_button)`: relative XPath может выйти к соседнему control, хотя target закреплён. [check_target:385](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/src/max_logistics_collector/max_browser.py#L385) проверяет карточку и метку, но не принадлежность нажатой кнопки. [controls click:447](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/src/max_logistics_collector/max_browser.py#L447) выполняется по внешнему элементу. Это нарушает задокументированный descendant-контракт [menu_button](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/docs/e1-runtime.md#L475).

Ожидается: unsafe locator отвергается до input, внешний harmless counter остаётся 0, key не принимается. Фактически собственный synthetic followup аудитора: XPath count=1, `card.contains(button)=false`, `outside_clicks=1`, `_copy_key` вернул same-chat key B для выбранной oracle-карточки A/body `BODY-A`. Выполнены стадии `hover → controls_visible → controls_click → copy_action_visible → copy_action_click`; page errors отсутствуют. Контракт и функции runtime не патчились. Сборщик Events сохранял только стадии. Все запросы fulfilled локально; MAX/Store/persistent profiles не открывались.

Точное свидетельство: `browser-runtime-outside-diagnostic-results.json`, stdout и meta; 2026-11-10 16:41:10+03:00, exit 0, 1.7605106 s, новый audit68 venv. До этого общий двухсценарный probe дал здесь TimeoutError и 0 clicks; причина вариации не установлена. Это не объявляется исправлением тайм-аутов #47. Второй запуск был отдельно согласован как диагностика конкретного отказа, без расширения per-copy 1500 ms.

Последствия: неверная конфигурация локатора способна выполнить произвольное внешнее действие до отказа; свежесть clipboard и совпадение chat ID сами по себе этого не предотвращают. Показан также источник ошибочной связи key B с содержимым A в использующем `_copy_key` сборщике. Наличие такого locator в текущем приватном production-контракте и реальные изменения MAX не утверждаются.

Исправление ограничить этим механизмом: native CSS descendant selection или эквивалентная строгая проверка принадлежности той же pinned карточке непосредственно до native input. Сохранить rerender recovery только внутри неё, nonce/full-chat identity и исходный deadline. Добавить отрицательный regression на scope escape без clicks по посторонним элементам. Не включать массовый рефакторинг.

Блокирует дальнейшее развитие/новые запуски затронутого browser collection/enrichment до исправления и независимой перепроверки нового SHA. Также блокирует актуальный [PR #59](https://github.com/andreigkuznetsov/max-logistics-collector/pull/59) целиком: координатор независимого аудита `/root/system_audit68` отдельно изучил его diff/callgraph на snapshot `093dd0f59236fa9c0d00f48e2669c36974303473`, base `f582cd87ed6c6b4e9bfa66dae1ec14769053f360`, и установил использование общего `_copy_key` путями `history_reply.confirm_relation`, `QuoteProbeAdapter` и `SafeReplyAdapter`. Это фактическая оценка зависимости текущего PR, не предположение об изолированном будущем отчёте. Авторство этой integration assessment — координатор; наш audit SHA остаётся исключительно `8fa36f96ec9af64cda42c4a8d49ba06980e9254d`, runtime PR #59 никто из команды аудита не исполнял. Дефект не доказывает неверность исторически вручную принятых 14 сообщений/авторов. Known Reply root guard #56 — другой дефект.

Приёмка: валидные descendant controls сохраняют прежнее поведение; выходящий наружу locator даёт отказ до pointer/click; wrong external action не создаёт accepted key; независимый reviewer проверяет новый exact SHA.

## Самодостаточный локальный repro

Сохранить код ниже как `outside-repro.py`. Использовать новый audit venv, установленный из exact checkout с `[test,report,experiment]`, и уже установленные локальные Chromium binaries. Запуск: `python -B outside-repro.py --source PATH_TO_EXACT_CHECKOUT --browsers PATH_TO_LOCAL_BROWSER_BINARIES`. Код не меняет sys.path/PYTHONPATH, проверяет расположение импортированного модуля и exact Git SHA. Source HTML полностью synthetic и приведён здесь; реальные материалы MAX не нужны. Это переносимый вариант реально выполненного diagnostic скрипта с той же fixture/input последовательностью, со встроенным literal вместо чтения другой scratch-программы.

```python
"""Single BR-1 diagnostic; existing local synthetic fixture, never MAX."""
import argparse
import subprocess
from dataclasses import asdict
import json
import os
from pathlib import Path
import time
import traceback

parser=argparse.ArgumentParser()
parser.add_argument('--source',required=True,type=Path)
parser.add_argument('--browsers',required=True,type=Path)
args=parser.parse_args()
source=args.source.resolve(strict=True)
os.environ['PLAYWRIGHT_BROWSERS_PATH']=str(args.browsers.resolve(strict=True))
from playwright.sync_api import sync_playwright
from max_logistics_collector import max_browser
from max_logistics_collector.max_browser import BrowserAdapter,DomContract,parse_offset
from max_logistics_collector.storage import RunScope
assert Path(max_browser.__file__).resolve().is_relative_to(source/'src')
assert subprocess.check_output(['git','-c','safe.directory='+source.as_posix(),'-C',str(source),'rev-parse','HEAD'],text=True).strip()=='8fa36f96ec9af64cda42c4a8d49ba06980e9254d'
body='''<!doctype html><meta charset="utf-8">
<style>#timeline{width:700px;height:400px}.message{height:100px}</style>
<h1 id="title">TEST CHAT</h1><div id="timeline">
<button id="outside">OUTSIDE HARMLESS CONTROL</button><div class="day">2030-01-02</div>
<article class="message" data-oracle-source-id="A"><span class="text">BODY-A</span><time>09:01</time></article></div>
<script>
window.outsideClicks=0;window.clip='';
Object.defineProperty(navigator,'clipboard',{value:{writeText:async v=>{window.clip=v},readText:async()=>window.clip}});
document.querySelector('#outside').onclick=()=>{
 window.outsideClicks++;
 const b=document.createElement('button');b.textContent='Скопировать ссылку на сообщение';
 b.onclick=async()=>{await navigator.clipboard.writeText('https://max.ru/c/TEST-CHAT/B');b.remove()};document.body.append(b);
};
</script>'''
result={'source_sha':'8fa36f96ec9af64cda42c4a8d49ba06980e9254d','locators':{},'page_errors':[],'stages':[]}

with sync_playwright() as pw:
    browser=pw.chromium.launch(headless=True,timeout=10000)
    try:
        context=browser.new_context()
        context.route('**/*',lambda route:route.fulfill(body=body,content_type='text/html'))
        page=context.new_page()
        page.on('pageerror',lambda error:result['page_errors'].append(str(error)))
        page.goto('https://web.max.ru/',timeout=5000)
        page.locator('.message').evaluate('n=>n.setAttribute("data-audit-target","card")')
        target=page.locator('#timeline').locator('.message').and_(page.locator('[data-audit-target="card"]'))
        selectors=['xpath=../button[@id="outside"]','xpath=..','xpath=ancestor::div[@id="timeline"]/button[@id="outside"]',
            'xpath=ancestor::body//button[@id="outside"]']
        for selector in selectors:
            locator=target.locator(selector)
            result['locators'][selector]={'count':locator.count(),'contains':locator.evaluate_all(
                'ns=>ns.map(n=>document.querySelector(".message").contains(n))')}
        contract=DomContract(timeline='#timeline',message='.message',day='.day',text='.text',clock='time',
            author=None,link_pattern=r'https://max\.ru/c/(?P<chat>[^/]+)/(?P<message>[^/]+)',
            menu_button=selectors[0],chat_title='#title',timeout_ms=1500)
        adapter=BrowserAdapter(page,contract,RunScope('max','max_link','TEST-CHAT'),None,parse_offset('+03:00'),
            deadline=time.monotonic()+10,expected_title='TEST CHAT')
        class Events:
            def event(self,stage,**details):result['stages'].append(stage)
            def copy_state(self,*a,**k):pass
            def failure(self,*a,**k):pass
        adapter.diagnostics=Events()
        node=page.locator('.message').element_handle()
        try:result['accepted_key']=asdict(adapter._copy_key(node))
        except BaseException as error:
            result['error_type']=type(error).__name__
            result['synthetic_call_log']=str(error)
            result['synthetic_traceback']=''.join(traceback.format_exception(error))
        finally:node.dispose()
        result['outside_clicks']=page.evaluate('window.outsideClicks')
        context.close()
    finally:browser.close()
path=Path(__file__).with_name('browser-runtime-outside-diagnostic-results.json')
path.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(result,ensure_ascii=False,indent=2))

```


---

## Приложение D. Issue #73, BR-2: полный переносимый repro

# Не принимать автора по stale source key после переиспользования connected карточки

Приоритет: P1. Подтверждённый дефект принадлежности данных в общем аудите #68, проверяющий `/root/system_audit68/browser_runtime`, отдельный контекст, без участия в реализации. Exact SHA: `8fa36f96ec9af64cda42c4a8d49ba06980e9254d`.

[ReplyAuthorResolver.find:81](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/src/max_logistics_collector/reply_author.py#L81) копирует свежий key, после чего проверяет только текст и connected node. [resolve:115](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/src/max_logistics_collector/reply_author.py#L115) читает текущий own header и принимает его для ранее скопированного key. [Базовый check_target:385](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/src/max_logistics_collector/max_browser.py#L385) проверяет DOM identity, но не source identity. Same connected node при виртуализации может представлять другое сообщение с тем же текстом. Совпадение текста само по себе по правилам проекта не доказывает принадлежность результата.

Минимальный фактически выполненный сценарий использует [tracked sanitized fixture](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/tests/reply-author-page.html) и её конфиг. Оставлена одна карточка A/Alice с `SAME BODY`. В JS fixture, после `clipboard.writeText(oldKeyA)`, тот же connected элемент переиспользуется как B/Bob; текст не изменяется. Функции runtime не патчатся, input остаётся штатным.

Ожидается: при `resolve(keyA, 'SAME BODY')` отказ/отсутствие чужого имени. Фактически:

```json
{"requested_source_message_id":"A","accepted_author":{"name":"Bob","origin":"message_header"},"same_connected_node":true,"current_source_message_id":"B"}
```

Точное свидетельство: `browser-runtime-repro-results.json`, stdout и meta; собственный новый probe аудитора, 2026-11-10 16:37:49+03:00, exit 0, 2.9432768 s для двух коротких сценариев. CPython 3.14.10 / Playwright 1.64.1, imports checked against exact source. Только headless непостоянный context, все запросы route-fulfilled локально; MAX, Store, авторизация и существующие profiles не открывались. Для этого finding повтор не выполнялся.

Последствие: [enrich_pass:36](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/src/max_logistics_collector/author_enrichment.py#L36) превращает такой принятый результат в author-only observation для key A. Таким образом возможно обогащение чужим именем. Сам Store в probe не вызывался; сохранение — установленный статический путь вызова, а не отдельный реально выполненный COMMIT. Реальный reuse DOM в MAX и неверность 14 исторически вручную принятых имён не утверждаются.

Существующие отрицательные тесты replacement/detach проверяют потерю старого узла, но не смену source key внутри того же connected узла с совпадающим текстом. Known Reply root guard #56 — другой дефект. Новые успешные synthetic проверки не исправляют исторические deadline failures #47.

Нужно отдельно ограниченное исправление подтверждения source association на протяжении чтения/ввода и regression для same connected node + same text + different key. Механизм выбирать по наблюдаемому UI и действительному source evidence; не объявлять произвольный data-атрибут stable ID и не восстанавливать цель по позиции/тексту. Недостаточно одного connected handle.

Блокирует развитие/новые browser enrichment, затрагивающие этот путь, до исправления и независимой перепроверки. Для #59 блокирует повторный сбор/обогащение через этот механизм; отдельное read-only построение первого отчёта из уже принятой БД без MAX не опровергнуто. Приёмка: чужой автор не принимается, detached/reordered/duplicate/current-positive кейсы сохраняют правильные остановки/результаты; reviewer проверяет новый SHA.

## Самодостаточный локальный repro

Сохранить код ниже как `connected-rebind-repro.py`. Использовать новый audit venv, установленный из exact checkout с `[test,report,experiment]`, и существующие локальные Chromium binaries. Запуск: `python -B connected-rebind-repro.py --source PATH_TO_EXACT_CHECKOUT --browsers PATH_TO_LOCAL_BROWSER_BINARIES`. Source нужен для проверки SHA/import location и чтения двух tracked sanitized файлов. sys.path/PYTHONPATH не подменяются. Ни реальные HTML MAX, ни профили не нужны. Это выделенный из реально выполненной двухсценарной программы неизменный BR-2 helper, без повторного исполнения после выделения.

```python
"""Independent audit #68: local fulfilled synthetic DOM only, no MAX access."""
from dataclasses import asdict
import argparse
from importlib.metadata import version
import json
import os
from pathlib import Path
import subprocess
import sys
import time

parser=argparse.ArgumentParser()
parser.add_argument('--source',required=True,type=Path)
parser.add_argument('--browsers',required=True,type=Path)
args=parser.parse_args()
SOURCE = args.source.resolve(strict=True)
EVIDENCE = Path(__file__).resolve().parent
os.environ['PLAYWRIGHT_BROWSERS_PATH'] = str(args.browsers.resolve(strict=True))
from playwright.sync_api import sync_playwright
from max_logistics_collector import max_browser, reply_author
from max_logistics_collector.max_browser import BrowserAdapter, DomContract, parse_offset
from max_logistics_collector.storage import RunScope, MessageKey
from max_logistics_collector.reply_author import ReplyAuthorResolver

EXACT_SHA='8fa36f96ec9af64cda42c4a8d49ba06980e9254d'
actual_sha=subprocess.check_output(['git','-c','safe.directory='+SOURCE.as_posix(),
    '-C',str(SOURCE),'rev-parse','HEAD'],text=True).strip()
assert actual_sha==EXACT_SHA
imports={m.__name__:Path(m.__file__).resolve().relative_to(SOURCE).as_posix()
    for m in (max_browser,reply_author)}
assert all(value.startswith('src/max_logistics_collector/') for value in imports.values())


def page_for(browser, body):
    context = browser.new_context(permissions=['clipboard-read','clipboard-write'])
    requests = []
    def intercept(route):
        requests.append(route.request.url)
        route.fulfill(body=body, content_type='text/html')
    context.route('**/*', intercept)
    page = context.new_page()
    page.goto('https://web.max.ru/')
    return context, page, requests


def connected_rebind(browser):
    body=(SOURCE/'tests/reply-author-page.html').read_text(encoding='utf-8')
    before="await navigator.clipboard.writeText('https://max.ru/c/TEST-CHAT/'+key);menu.remove();"
    after="""await navigator.clipboard.writeText('https://max.ru/c/TEST-CHAT/'+key);
    if(key==='A') {window.rebound=true;card.dataset.key='B';card.querySelector('.bubble > .bubbleContent > .header .name').textContent='Bob';}
    menu.remove();"""
    assert body.count(before)==1
    body=body.replace(before,after)
    context,page,requests=page_for(browser,body)
    try:
        page.locator('.history .scrollListScrollable').evaluate('n=>n.scrollTop=0')
        page.locator('[data-key=B]').wait_for()
        page.locator('[data-key=B], [data-key=C]').evaluate_all('ns=>ns.forEach(n=>n.remove())')
        page.locator('[data-key=A]').evaluate('n=>window.originalCard=n')
        contract=DomContract(**json.loads((SOURCE/'tests/reply-author-config.json').read_text())['contract'])
        adapter=BrowserAdapter(page,contract,RunScope('max','max_link','TEST-CHAT'),None,
            parse_offset('+03:00'),expected_title='TEST CHAT',deadline=time.monotonic()+10,scroll_limit=4)
        result=ReplyAuthorResolver(adapter).resolve(MessageKey('max','max_link','TEST-CHAT','A'),'SAME BODY')
        return {'requested_source_message_id':'A','accepted_author':asdict(result.author),
            'same_connected_node':page.evaluate('originalCard.isConnected && originalCard===document.querySelector("[data-key=B]")'),
            'current_source_message_id':page.evaluate('originalCard.dataset.key'),
            'all_requests_locally_fulfilled':requests,'fixture_mutation':'copy handler rebinds same node after writing old key; adapter untouched'}
    finally:context.close()


with sync_playwright() as pw:
    browser=pw.chromium.launch(headless=True,timeout=10000)
    try:result={'exact_source_sha':actual_sha,'installed_modules':imports,'connected_rebind':connected_rebind(browser)}
    finally:browser.close()
print(json.dumps(result,ensure_ascii=False,indent=2))
```


---

## Приложение E. Issue #71, SR-1: полный переносимый repro

# B5: повтор finish_run подтверждает незакоммиченный failed после отказа COMMIT и ROLLBACK

Приоритет: **P2**. Серьёзность: **средняя**. Подтверждённый дефект обработки ошибок; найден независимым общим аудитом #68 на `8fa36f96ec9af64cda42c4a8d49ba06980e9254d`. Проверяющий `/root/system_audit68/storage_recovery`, отдельный контекст без участия в реализации.

Блокирует дальнейшее развитие и приёмку затронутого пути B5 после отказа транзакции. **Не блокирует весь фактический этап #59:** по отдельной проверке ведущим его diff/call graph этот этап включает Store v4, миграции/backup и native browser linking, но не меняет и не вызывает `CollectionSession.finish_run/get_run`; `reply_processing` использует raw Store.finish_run. Вывод относится именно к этой границе затронутого пути, а не к предположению, что #59 состоит только из Excel-изменений. Не разрешает merge или закрытие других Issue.

## Поведение и доказательство

После отказа одновременно `COMMIT` и `ROLLBACK` реальное SQLite-соединение сохраняет незавершённую транзакцию. `CollectionSession._check` не проверяет это состояние. `get_run` читает provisional `failed`, а повтор `finish_run(..., 'failed', ...)` возвращает успешный `CollectionFinish(run.status='failed', backup_state='not_required')`, хотя независимый SQL-reader и новый managed-контекст видят сохранённый `running`.

Ожидается отказ чтения/повтора как подтверждения сохранённого результата до закрытия контекста и нового безопасного открытия. Возвращать provisional-данные как сохранённый terminal run нельзя. Такой запрет уже реализован отдельно в `RunMaintenance._check`.

Код точного проверенного commit:

- [CollectionSession._check, строка 76](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/src/max_logistics_collector/collection_workflow.py#L76).
- [Повтор и ранний возврат not_required, строка 219](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/src/max_logistics_collector/collection_workflow.py#L219).
- [Store._write, строка 190](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/src/max_logistics_collector/storage/sqlite.py#L190).
- [Пример существующей защиты RunMaintenance, строка 48](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/src/max_logistics_collector/run_recovery.py#L48).
- [Контракт повтора по сохранённому завершению](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/docs/collection-workflow.md#L47).

Собственный короткий repro независимого проверяющего: CPython 3.14.10 AMD64, Windows, пакет импортирован из exact frozen checkout; exit 0, **1.0553512 s**. Фактический результат:

```json
{
  "first_finish_exception": "CollectionError",
  "transaction_after_failed_commit_and_rollback": true,
  "same_session_get_run": "failed",
  "retry_returned_run_status": "failed",
  "retry_returned_backup_state": "not_required",
  "transaction_after_successful_retry_result": true,
  "independent_saved_status_before_context_exit": "running",
  "reopened_saved_status": "running"
}
```

Это fault injection через SQLite authorizer на новой синтетической БД, тот же вид проверки отказов, что применяется в `tests/test_run_recovery.py`. Естественный отказ диска/SQLite не воспроизводился. Пользовательские данные, MAX и авторизация не открывались. Дефект существовал уже до `c1feb5b3b67f9a9335ac083ba389e70f5186ce49`; он не приписывается новым PR интервала.

## Самодостаточное минимальное воспроизведение

В установленном тестовом окружении exact commit на Windows/локальном NTFS. Скрипт создаёт только новый приватный синтетический TEMP-каталог; существующие данные не использует и не удаляет.

```python
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
import sqlite3
import tempfile
from uuid import uuid4

from max_logistics_collector import collection_workflow as workflow, managed
from max_logistics_collector.private_files import private_directory
from max_logistics_collector.storage import RunScope, open_store

root = Path(tempfile.gettempdir()) / ('audit-b5-' + uuid4().hex)
private_directory(root, exclusive=True)
source, profile = root / 'synthetic.sqlite3', root / 'profile'
with open_store(source, create=True):
    pass
sid = managed.bootstrap_store(source, profile_dir=profile).storage_id
now = datetime(2030, 1, 2, tzinfo=UTC)
with workflow.managed_collection(sid, profile_dir=profile, clock=lambda: now) as flow:
    run = flow.start_run(RunScope('max', 'max_link', 'Synthetic'), 'browser')
    connection = flow._store._connection

    def deny_end(action, arg1, arg2, database, origin):
        if action == sqlite3.SQLITE_TRANSACTION and arg1 in ('COMMIT', 'ROLLBACK'):
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    connection.set_authorizer(deny_end)
    try:
        try:
            flow.finish_run(run, 'failed', error_code='synthetic')
        except workflow.CollectionError:
            pass
        else:
            raise AssertionError('Expected initial COMMIT failure')
    finally:
        connection.set_authorizer(None)
    assert connection.in_transaction
    assert flow.get_run(run).status == 'failed'
    retry = flow.finish_run(run, 'failed', error_code='synthetic')
    assert retry.run.status == 'failed' and retry.backup_state == 'not_required'
    assert connection.in_transaction
    with closing(sqlite3.connect(source, autocommit=True)) as reader:
        assert reader.execute('SELECT status FROM runs WHERE id=?', (run,)).fetchone() == ('running',)
with workflow.managed_collection(sid, profile_dir=profile) as reopened:
    assert reopened.get_run(run).status == 'running'
print('confirmed: successful retry reported failed while saved run remained running')
```

## Ограниченное исправление и приёмка

Защитить B5 от unresolved SQL transaction после неудачного завершения/отката. До закрытия и нового открытия не возвращать provisional `get_run` и не подтверждать идемпотентный `finish_run`. Не выполнять автоматический COMMIT для разблокировки.

Добавить регрессию на реальном синтетическом соединении с отказом обоих завершающих операторов, затем проверить запрет чтения/повтора в том же контексте, сохранённый `running` после подтверждённого close/reopen и обычную работу после успешного rollback. Исправление — отдельный атомарный PR с независимым ревью нового SHA.


---

## Приложение F. Комментарий Issue #3, SR-2: полный переносимый repro

# Health: неканонический observed_at допускается как здоровый, но ломает точный retry

Приоритет: **P3**, неблокирующий. Серьёзность: **низкая**, условная порча сохранённого представления. Независимый общий аудит #68, commit `8fa36f96ec9af64cda42c4a8d49ba06980e9254d`, проверяющий `/root/system_audit68/storage_recovery`.

**Не является регрессией нормального публичного API и не блокирует #59.** Все штатные записи API канонизируют время. Для воспроизведения намеренно изменяется один столбец новой синтетической БД прямым SQL. Неподдерживаемая SQL-сериализация не объявляется поддерживаемым способом импорта. Замечание относится к проверяющему здорового снимка, а не к разрешению сторонних записей или обещанию полной сохранности произвольно повреждённой истории.

## Ожидаемое и фактическое

[Контракт БД, строка 65](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/docs/database.md#L65) задаёт сохранённое время наблюдения и записи `YYYY-MM-DDTHH:MM:SS.ffffffZ`.

Если синтетическая SQL-порча меняет только `observations.observed_at` на тот же момент в виде `2030-01-02T00:00:00.000000+00:00` либо `2030-01-02T00:00:00Z`, schema/integrity/FK и `validate_history` проходят. Bootstrap, B1 VERIFIED и B2 publication также проходят, но точный retry первоначального наблюдения получает `IdempotencyConflictError`.

Ожидается отказ health на неканоническом сохранённом timestamp до объявления снимка здоровым. Исправлять исходный файл проверяющий не должен. Не требуется replay merge или установление исторической полноты.

Причина: [Store._record_values, строка 250](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/src/max_logistics_collector/storage/sqlite.py#L250) нормализует время до проверки [health](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/src/max_logistics_collector/storage/health.py#L70), поэтому исходное представление уже потеряно. [Проверка retry, строка 354](https://github.com/andreigkuznetsov/max-logistics-collector/blob/8fa36f96ec9af64cda42c4a8d49ba06980e9254d/src/max_logistics_collector/storage/sqlite.py#L354) сравнивает исходный TEXT с канонизированным входом.

Последствие при такой порче: копия проходит существующий healthy-путь и сохраняет несовместимость точного retry. Не обнаружены изменение payload, неправильное принятие нового текста, нарушение SQL-атомарности или спонтанное возникновение такого представления через штатный API.

## Собственная проверка

CPython 3.14.10 AMD64 / Windows; exact frozen checkout импортирован через отдельное audit68-venv. Скрипт на новых приватных TEMP-БД: exit 0, **3.487864 s**. Три случая:

| Сохранённый observed_at | Health/bootstrap/B1/B2 | Точный retry |
| --- | --- | --- |
| `2030-01-02T00:00:00.000000Z`, контроль | прошли | исходный результат |
| `2030-01-02T00:00:00.000000+00:00` | прошли | `IdempotencyConflictError` |
| `2030-01-02T00:00:00Z` | прошли | `IdempotencyConflictError` |

Для каждого случая independent integrity=`ok`, FK пусты, нормализованный момент совпадает, source bytes после bootstrap/backup/проверки retry не изменились. MAX, пользовательские данные и авторизация не использовались. Это общий аудит существовавшего поведения, а не атрибуция новым PR интервала.

## Самодостаточный минимальный repro

На Windows/локальном NTFS с установленным exact commit. Только новая приватная синтетическая TEMP-БД; существующие каталоги не используются и не удаляются.

```python
from datetime import UTC, datetime
from pathlib import Path
import tempfile
from uuid import uuid4

from max_logistics_collector import managed
from max_logistics_collector.private_files import private_directory
from max_logistics_collector.storage import (
    IdempotencyConflictError, MessageKey, MessageObservation,
    RunScope, TextReading, open_store,
)
from max_logistics_collector.storage.health import validate_history

root = Path(tempfile.gettempdir()) / ('audit-time-' + uuid4().hex)
private_directory(root, exclusive=True)
db, profile = root / 'synthetic.sqlite3', root / 'profile'
now = datetime(2030, 1, 2, tzinfo=UTC)
reading = MessageObservation(MessageKey('max', 'max_link', 'Synthetic', 'ID'),
                             now, TextReading('complete', 'synthetic text'))
with open_store(db, create=True, clock=lambda: now) as store:
    run = store.start_run(RunScope('max', 'max_link', 'Synthetic'), 'browser')
    store.observe(run, 'operation', reading)
    # Deliberate SQL representation corruption; never a supported import API.
    store._connection.execute('UPDATE observations SET observed_at=?',
                             ('2030-01-02T00:00:00.000000+00:00',))
    assert store._connection.execute('PRAGMA integrity_check').fetchall() == [('ok',)]
    assert store._connection.execute('PRAGMA foreign_key_check').fetchall() == []
    validate_history(store._connection)  # Expected refusal is missing.
sid = managed.bootstrap_store(db, profile_dir=profile).storage_id
with managed.managed_open(sid, profile_dir=profile) as store:
    store.backup_to(root / 'verified.sqlite3')
    store.publish_backup(str(uuid4()))
    try:
        store.observe(run, 'operation', reading)
    except IdempotencyConflictError:
        print('confirmed: accepted healthy snapshot rejects exact retry')
    else:
        raise AssertionError('Expected current implementation to expose the gap')
```

## Ограниченное исправление и приёмка

Проверять исходную сериализацию служебного времени в health без изменения исходника, согласовав полный перечень полей. Добавить две отрицательные фикстуры выше и положительный canonical-контроль. Сохранить поддержку разных aware-offset у входного наблюдения: публичный API уже нормализует их до сохранения. Не расширять эту задачу в полный replay-validator или массовый рефакторинг.
