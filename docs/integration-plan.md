# Порядок интеграции PR после документального журнала

Предсливная сверка #67 на 10.11.2026. База main: `078e9893fc2ff2fa873d989521c2165966739577`,
обычный merge #51. Рабочий код main остаётся v2; #53/#55/#59/#60/#62/#64 открыты.
Согласованные требования — [R01–R22](analytics-reporting-requirements.md#требования-mvp),
их реализация — [матрица](mvp-requirements-status.md).
Результат 806 авторов/806 собственных цитат/156 связей — прежний MAX на runtime4a7b,
а не новый опыт, полнота истории, статистика нарушений или код main.

## Фактические зависимости

```mermaid
flowchart LR
    MAIN[main после PR51] --> P53[PR53: реестр]
    P53 --> P55[PR55: каталог и год]
    P55 --> AUDIT[Общий аудит до следующего рабочего PR]
    AUDIT --> P59[PR59: связи и Excel]
    P59 --> P60[PR60: ограниченный обход]
    P60 --> P62[PR62: предварительные записи]
    P62 --> P64[PR64: восстановление и headless]
    MAIN --> DOC[PR67: документационная матрица]
```

Git ancestry подтверждает: каждый parent head входит в следующий, #64 включает
heads #53/#55/#59/#60/#62. При будущей интеграции сохранять историю обычным merge,
затем проверить следующий base и итоговый diff. Прямое слияние #64 не заменяет
приёмку всех этапов. Активные ветки/worktrees не переключались: оба документационных
merge подготовлены в отдельных detached worktree; исходные local refs сохранены.

| PR / назначение | Фактический base и head | Готовность / конкретное препятствие |
| --- | --- | --- |
| [#51](https://github.com/andreigkuznetsov/max-logistics-collector/pull/51), журнал | base до merge: main eeacf85b; проверенный head `feaa508fcd6c2fa00ce80d35219153c3b15c4669`; merge `078e9893fc2ff2fa873d989521c2165966739577` | **MERGED**. Весь журнал main и 69 исторических строк сохранены; #50 completed. Старый конфликт со сведениями #49 разрешён без удаления записей |
| [#53](https://github.com/andreigkuznetsov/max-logistics-collector/pull/53), реестр | main → `10d4e91db2df39d7c4dd53149ed3bf7ce55b1f9e` | Следующий этап, но не готов к немедленному merge: после #51 локальный merge-tree подтверждает конфликт `docs/audit-log.md`. После #67 нужна сверка нового результата; source-head/review не менялись |
| [#55](https://github.com/andreigkuznetsov/max-logistics-collector/pull/55), каталог/год | `feat/first-message-register` @10d4e91 → `f582cd87ed6c6b4e9bfa66dae1ec14769053f360` | Зависит от #53. При обновлении базы/head нужны новая сверка/review; историческая структура по дате рейса ещё не реализована |
| [#59](https://github.com/andreigkuznetsov/max-logistics-collector/pull/59), Store v4/Excel | `feat/catalog-import-year` @f582cd8 → `093dd0f59236fa9c0d00f48e2669c36974303473` | #55, draft, общий аудит после пятого рабочего PR. Ранние runtime/v4 проверки не присваивают этому SHA поздние результаты #64 |
| [#60](https://github.com/andreigkuznetsov/max-logistics-collector/pull/60), обход истории | `feat/reply-links` @093dd0f → `06c7417eeec003e02ad4e8d691b43843eca73173` | #59 и draft. Полнота истории не доказана; возможна интеграция только как ограниченного прототипа, #41 остаётся открытой |
| [#62](https://github.com/andreigkuznetsov/max-logistics-collector/pull/62), предварительные записи | `feat/full-chat-history` @06c7417 → `bb055c6d7562df4900aae055620bc5abbe6b2716` | #60 и draft. Старые UUID после закрытия браузера автоматически не связываются |
| [#64](https://github.com/andreigkuznetsov/max-logistics-collector/pull/64), восстановление/обогащение | `feat/provisional-menu-failures` @bb055c6 → `1503712a016d45f5590b27670c4478408de31bed` | #62, draft, аудит/новые базы. #66 локально исправлена: независимые53passed, src совпадает с runtime4a7b; это scoped-проверка, не новый общий аудит или MAX |

Read-only `git merge-tree --write-tree` для подготовленного дерева #67 и неизменного head #53 подтверждает конфликты: `docs/analytics-reporting-requirements.md`, `docs/audit-log.md`. Проверка не меняет ветку #53 и рабочие файлы; после реального merge #67 повторить только сверку её статуса.

Ранее сохранённый baseRefOid #51 был30fea492, хотя baseRef.target уже указывал на
main eeacf85b; это исторический снимок, не удаление политики. Слияние #51 имеет
родителей eeacf85b и проверенный feaa508. Полные прежние описания и независимые
отчёты сохранены, нынешние русские описания не заменяют их исторические результаты.

## Ревью, checks и Development

| PR | Точное ревью / ограничения охвата | Development |
| --- | --- | --- |
| #51 | [feaa508](https://github.com/andreigkuznetsov/max-logistics-collector/pull/51#pullrequestreview-5839631432), проверены обе записи/счётчик/ссылки; обычный merge выполнен | После merge closingIssuesReferences → #50, completed; проверить свежим API |
| #53 | [10d4e91](https://github.com/andreigkuznetsov/max-logistics-collector/pull/53#pullrequestreview-5813400869); новое разрешение конфликта ещё не проверено | closing-reference к #52 |
| #55 | [f582cd8](https://github.com/andreigkuznetsov/max-logistics-collector/pull/55#pullrequestreview-5814629578), прежние runtime/системные результаты отдельно | closing-reference к #54 |
| #59 | [093dd0f](https://github.com/andreigkuznetsov/max-logistics-collector/pull/59#pullrequestreview-5816755512), runtime/v4 на530a и предках | **Нет**; обычные ссылки #59↔#58 — принятое пользователем исключение |
| #60 | [06c7417](https://github.com/andreigkuznetsov/max-logistics-collector/pull/60#pullrequestreview-5817217181), runtime/system на0c34 | **Нет**; обычные ссылки на #41/#58/#46 не Development |
| #62 | [feature](https://github.com/andreigkuznetsov/max-logistics-collector/pull/62#pullrequestreview-5817305568) и [системная delta](https://github.com/andreigkuznetsov/max-logistics-collector/pull/62#pullrequestreview-5817305621), bb055 | #61 → связанная ветка → PR62, без closing |
| #64 | [runtime4a7b](https://github.com/andreigkuznetsov/max-logistics-collector/pull/64#issuecomment-6760032258), [исправление66на1503712](https://github.com/andreigkuznetsov/max-logistics-collector/pull/64#pullrequestreview-5839344263):53passed, только локально | #63 → связанная ветка → PR64; к66обычнаяRefs, новыхclosingнет |

#67 фактически связан с #57 через closingIssuesReferences, linkedBranches пуст.
Критерии #57 — актуальность документов/статусов, не реализация всех R01–R22;
закрытие оценивается только после проверенного merge. #41/#46/#28/#29/#20/#58/#63
и другие многоэтапные задачи этим не завершаются. Для #59/#60 не повторять
отклонённый API и не добавлять closing-reference к незавершённым #58/#41.

При подготовке видимые branchProtectionRules пусты, у открытых PR не было inline
threads и checks; COMMENTED/обычные отчёты — не формальный APPROVED и не новый
зелёный runtime-прогон. REST-защиты/rulesets ограничены403, настройки не менялись.
Перед каждым merge заново сверить main/base/head/обязательные checks/замечания,
Development и точное независимое ревью. Использовать обычный merge без bypass.

## Учёт аудита и следующий шаг

Последний завершённый общий аудит проверил `c1feb5b3b67f9a9335ac083ba389e70f5186ce49`.
Фактические first-parent merge-diff после него: #37/#22/#45 — рабочие (**3**),
#38/#36/#40/#43/#44/#49/#51 — документы (0). Прямых first-parent commits нет.
#67 даёт0; история и счётчик не обнуляются scoped-проверками v3/v4/состояний.

1. Документационные #51 и #67 разрешены пользователем; #51 уже включён. #67
   перед merge проходит новое независимое ревью итогового SHA. Runtime-тесты
   для Markdown не повторяются, рабочие PR этим не принимаются.
2. Следующий атомарный шаг — подготовить #53 к новой main: согласовать только
   обнаруженные документальные конфликты с сохранением журнала/матрицы/политики,
   оценить фактический diff и проверить новый SHA независимо. В этой задаче #53
   не меняется и не сливается. После возможного #53 счётчик станет4, после #55 —5.
3. До следующего рабочего merge #59 нужен завершённый общий аудит фактического
   интегрированного состояния после #55. Далее #59→#60→#62→#64 с проверкой баз,
   точных SHA и досрочных оснований схемы/состояний. Перед релизом — точный release SHA.
4. #66 больше не прежний красный тестовый барьер. #56/#65 сохраняют исходный
   неблокирующий статус; #47 — неустановленные deadline причины. Восемь UUID,
   историческое emoji-различие и полнота остаются [отдельными ограничениями](remaining-evidence.md).

План не разрешает merge остальных PR, снятие их draft, закрытие многоэтапных задач,
изменение пользовательских данных или новый MAX. Coverage unknown; регулярный
сбор не принят, предварительный реестр не статистика нарушений.
