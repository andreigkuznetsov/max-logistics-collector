# Дополнение к аудиту #68: интеграция исправлений

Дата: 10 ноября 2026 (Europe/Moscow). Это сверка основного агента, не новый общий аудит.
Исходный объект независимого аудита — `8fa36f96ec9af64cda42c4a8d49ba06980e9254d`.
[Исходный полный отчёт](2026-11-10-system-audit-68.md) сохранён побайтно:
SHA-256 `9e81aecb1880dfb8164493b80571fee58c4a7856453879a5186e3ada676d950b`.
Прежние выводы относятся к исходному SHA; нижеследующее описывает последующие исправления.

## Границы и критерии

Только сверка приёмки #71/#72/#73 после их интеграции, публикация доказательств и актуализация #74.
Рабочий код не меняется. Для каждого требования нужны регрессия на synthetic данных,
независимое ревью точного head и подтверждение интеграции на main. Merge #74,
закрытие #68, переход к #59 и приёмка реального MAX не входят в этот шаг.

## Слияния и независимые ревью

| Issue / PR | Проверенный head | Merge в main | Независимый отчёт |
| --- | --- | --- | --- |
| #71 / #78 | d34f5d07fee5964786471fb860b4ed71cc865b8d | 22be9ab20e5da48d27057d5ff24cdfec89a7fb71 | [ревью #78](https://github.com/andreigkuznetsov/max-logistics-collector/pull/78#pullrequestreview-5846497585) |
| #72 / #75 | 6289fdb3ad4b1b7498639bad00611989a9bd2ac1 | 83a3a23405d3ece681272bad07af8b57a7031799 | [ревью #75](https://github.com/andreigkuznetsov/max-logistics-collector/pull/75#pullrequestreview-5847382079) |
| #73 / #77 | 28c212d6cf42363eeeac3b1d67c5136a9984dd0b | 5c2c0bc6a68137d504de433b93743b1212abf3d6 | [ревью #77](https://github.com/andreigkuznetsov/max-logistics-collector/pull/77#pullrequestreview-5847830105) |

GitHub повторно подтвердил MERGED для всех трёх PR и точный SHA main
`5c2c0bc6a68137d504de433b93743b1212abf3d6`. Повторных merge не было.

## Сверка требований

| Требование | Доказательство в tests на объединённой main | Вывод в пределах synthetic проверки |
| --- | --- | --- |
| #71: после отказа COMMIT и ROLLBACK нельзя читать provisional failed или успешно повторять finish; без автоматического COMMIT | `test_collection_uncertainty.py`: `test_pending_failed_result_never_reported_as_saved`, `test_unresolved_transaction_blocks_all_b5_access_without_sql_or_publication`; настоящий SQLite authorizer запрещает оба оператора; независимый reader видит running | Выполнено |
| #71: после close/reopen сохранён running; успешный rollback оставляет контекст работоспособным | Там же: `test_successful_rollback_keeps_connection_usable_and_saved_running`, `test_close_reopen_then_explicit_maintenance_preserves_data_and_resumes`, обычное завершение/повтор и lost-response | Выполнено |
| #72: locator не выходит за закреплённую карточку; чужой control не получает native input | `test_menu_ownership.py`: `test_menu_locator_cannot_escape_pinned_card`, `test_native_input_checks_current_card_ownership`, `test_foreign_css_control_without_owned_control_never_produces_key` | Выполнено |
| #72: fresh key требует доказанного native input на принадлежащем control; closed HTML и synthetic hover разделены | Там же: `test_missing_owned_native_input_cannot_accept_menu_key`, `test_untrusted_synthetic_event_is_not_native_ownership_evidence`, `test_saved_closed_message_controls_are_empty_then_synthetic_hover_can_mount`, положительный owned-menu | Выполнено; active hover проверен synthetic |
| #73: connected reuse A→B не подтверждает автора A; header/Reply требуют свежего полного key, той же физической карточки | `test_author_association.py`: `test_same_connected_card_other_key_cannot_supply_author`, `test_confirmed_author_twice_on_same_card`, replacement/loss, duplicate key, header-change; финальная проверка использует защищённый `_copy_key` #72 | Выполнено |
| #73: ошибочный автор не сохраняется; deadline, draft и неопределённый input не приводят к небезопасному повтору | Там же: `test_rebind_author_not_committed_and_reopen_unchanged`, `test_session_deadline_expiring_in_recheck_prevents_acceptance`, `test_draft_appearing_after_close_is_preserved`, `test_unknown_reply_click_result_is_not_replayed` | Выполнено |

Независимые проверки авторов PR не присваиваются основному агенту. Ревью #77 отдельно
раскрывает исправление собственного тестового стенда: сначала 7 passed / 1 failed,
затем только исправленный сценарий 1 passed; это не единый прогон 8 passed.
Сверка не закрывает Issues и не подменяет общую приёмку #68.

## Восстановленный результат объединённой main

Работающих python/pytest процессов при возобновлении не обнаружено. Сохранены
`build/audit-fixes-integration/combined-meta.json`, `combined.xml`, `combined.log`:
**246 passed, 0 failed, 0 errors, 0 skipped**, exit 0; pytest 303.86 s.
XML содержит 246 тестов, meta указывает exact main SHA и imports из
`build/audit-fixes-main/src`. При возобновлении SHA-256 всех runtime файлов
из meta сверены с этим checkout. Повторный pytest не запускался.

Охват: reply_author, author_association, menu_ownership, max_browser,
collection_uncertainty, collection_workflow, run_recovery и девять целевых
history_probe/preflight случаев (deadline, loss, ambiguity, bound-card region,
wrong title, diagnostics, two-pass/reopen). Это целевой интеграционный прогон,
не полный новый системный аудит. Локальные логи не объявляются публичными артефактами;
публичная сводка с хешами публикуется вместе с дополнением.

## Учёт аудита и ограничения

Принятый baseline остаётся `c1feb5b3b67f9a9335ac083ba389e70f5186ce49`.
Учтённые рабочие PR: #37/#22/#45/#53/#55/#78/#75/#77 — **8**.
Только документы: #38/#36/#40/#43/#44/#49/#51/#67/#70 — 0; #74 также 0.
Фактические first-parent merge-diff проверены по сохранённым ledger/preflight;
последний diff #77 меняет reply_author, регрессии и документы. Прямых first-parent
commits вне PR нет. При будущем завершении #68 отсчёт от исходного проверенного
8fa сохранит последующие рабочие #78/#75/#77: **3**, а не 0.

Срок общего аудита уже наступил; барьер общей приёмки #68 не снят этим дополнением.
Адресные исправления имеют независимые ревью и synthetic подтверждение на main;
прежнее утверждение «исправлений нет» теперь историческое. Перед #59 нужна отдельная
проверка критериев #68 и самого diff #59. Системный аудит будущей main/release
и окончательная приёмка не заявляются. Существенные изменения схемы/состояний
и релиз остаются самостоятельными основаниями досрочного аудита.

MAX, реальные сообщения, профили, авторизация и пользовательские БД не открывались.
Coverage unknown, #47/#56, исторические 806/792 и полнота данных не переоценивались.
Первоначальный общий отчёт и результаты реального MAX не подменены synthetic тестами.
PR #74 остаётся draft; Issue #68 остаётся OPEN. Merge и закрытия не выполнялись.
