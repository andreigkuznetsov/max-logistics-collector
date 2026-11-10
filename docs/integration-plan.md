# Порядок интеграции после подготовки первого реестра

Предсливная сверка #53 на 10.11.2026; база main `66289ae0716f19b049e622cdbd7e949f405abec5` после #51/#67.
Первый реестр #53 интегрируется этим этапом, исходный runtime10d4e91 сохранён.
Открытые #55/#59/#60/#62/#64 не сливаются. Договор MVP —
[R01–R22](analytics-reporting-requirements.md#требования-mvp), статус —
[матрица](mvp-requirements-status.md). Реальные806/806/156 относятся к прежнему
MAX на4a7b, не к этому первому реестру/новому запуску/полноте чата.

## Фактические зависимости

```mermaid
flowchart LR
    MAIN[main после PR51 и PR67] --> P53[PR53: реестр]
    P53 --> P55[PR55: каталог и год]
    P55 --> AUDIT[Общий аудит до следующего рабочего PR]
    AUDIT --> P59[PR59: связи и Excel]
    P59 --> P60[PR60: ограниченный обход]
    P60 --> P62[PR62: предварительные записи]
    P62 --> P64[PR64: восстановление и headless]
```

Git ancestry исходной цепочки подтверждает: runtime-head #53 `10d4e91` входит
в #55, далее старые heads входят в следующие вплоть до #64. Новый интеграционный
head #53 с main после #67 ещё не входит в #55 и его потомков — их потребуется
обновить отдельно. При будущей интеграции сохранять историю обычным merge,
затем проверить следующий base и итоговый diff. Прямое слияние #64 не заменяет
приёмку всех этапов. Активные ветки/worktrees не переключались: оба документационных
merge подготовлены в отдельных detached worktree; исходные local refs сохранены.

| PR / назначение | Фактический base и head | Готовность / конкретное препятствие |
| --- | --- | --- |
| [#51](https://github.com/andreigkuznetsov/max-logistics-collector/pull/51), журнал | base до merge: main eeacf85b; проверенный head `feaa508fcd6c2fa00ce80d35219153c3b15c4669`; merge `078e9893fc2ff2fa873d989521c2165966739577` | **MERGED**. Весь журнал main и 69 исторических строк сохранены; #50 completed. Старый конфликт со сведениями #49 разрешён без удаления записей |
| [#53](https://github.com/andreigkuznetsov/max-logistics-collector/pull/53), первый реестр | база main `66289ae0716f19b049e622cdbd7e949f405abec5`; runtime-код/тесты совпадают с10d4e91, итоговый head фиксируется в PR | Два конфликта документов разрешены с сохранением требований/истории; обычный merge разрешён после новых проверок и независимого ревью точного SHA |
| [#55](https://github.com/andreigkuznetsov/max-logistics-collector/pull/55), каталог/год | ветка #53, исходная точка10d4e91 → `f582cd87ed6c6b4e9bfa66dae1ec14769053f360` | Следующий отдельный этап: новая main/база и документальные конфликты; точный будущий diff и SHA ещё не проверены. Историческая структура по дате рейса не реализована |
| [#59](https://github.com/andreigkuznetsov/max-logistics-collector/pull/59), Store v4/Excel | `feat/catalog-import-year` @f582cd8 → `093dd0f59236fa9c0d00f48e2669c36974303473` | #55, draft, общий аудит после пятого рабочего PR. Ранние runtime/v4 проверки не присваивают этому SHA поздние результаты #64 |
| [#60](https://github.com/andreigkuznetsov/max-logistics-collector/pull/60), обход истории | `feat/reply-links` @093dd0f → `06c7417eeec003e02ad4e8d691b43843eca73173` | #59 и draft. Полнота истории не доказана; возможна интеграция только как ограниченного прототипа, #41 остаётся открытой |
| [#62](https://github.com/andreigkuznetsov/max-logistics-collector/pull/62), предварительные записи | `feat/full-chat-history` @06c7417 → `bb055c6d7562df4900aae055620bc5abbe6b2716` | #60 и draft. Старые UUID после закрытия браузера автоматически не связываются |
| [#64](https://github.com/andreigkuznetsov/max-logistics-collector/pull/64), восстановление/обогащение | `feat/provisional-menu-failures` @bb055c6 → `1503712a016d45f5590b27670c4478408de31bed` | #62, draft, аудит/новые базы. #66 локально исправлена: независимые53passed, src совпадает с runtime4a7b; это scoped-проверка, не новый общий аудит или MAX |

Исторический прогноз перед этим этапом: main после #67 и прежний #53 конфликтовали в `docs/analytics-reporting-requirements.md` и `docs/audit-log.md`. Оба конфликта разрешены в нынешнем head #53; исходная ветка в занятом worktree не переключалась.

Ранее сохранённый baseRefOid #51 был30fea492, хотя baseRef.target уже указывал на
main eeacf85b; это исторический снимок, не удаление политики. Слияние #51 имеет
родителей eeacf85b и проверенный feaa508. Полные прежние описания и независимые
отчёты сохранены, нынешние русские описания не заменяют их исторические результаты.

## Ревью, checks и Development

| PR | Точное ревью / ограничения охвата | Development |
| --- | --- | --- |
| #51 | [feaa508](https://github.com/andreigkuznetsov/max-logistics-collector/pull/51#pullrequestreview-5839631432), проверены обе записи/счётчик/ссылки; обычный merge выполнен | После merge closingIssuesReferences → #50, completed; проверить свежим API |
| #53 | [исходный10d4e91](https://github.com/andreigkuznetsov/max-logistics-collector/pull/53#pullrequestreview-5813400869); новое точное ревью публикуется в PR перед merge | closing-reference к #52; после merge проверить сохранность |
| #55 | [f582cd8](https://github.com/andreigkuznetsov/max-logistics-collector/pull/55#pullrequestreview-5814629578), прежние runtime/системные результаты отдельно | closing-reference к #54 |
| #59 | [093dd0f](https://github.com/andreigkuznetsov/max-logistics-collector/pull/59#pullrequestreview-5816755512), runtime/v4 на530a и предках | **Нет**; обычные ссылки #59↔#58 — принятое пользователем исключение |
| #60 | [06c7417](https://github.com/andreigkuznetsov/max-logistics-collector/pull/60#pullrequestreview-5817217181), runtime/system на0c34 | **Нет**; обычные ссылки на #41/#58/#46 не Development |
| #62 | [feature](https://github.com/andreigkuznetsov/max-logistics-collector/pull/62#pullrequestreview-5817305568) и [системная delta](https://github.com/andreigkuznetsov/max-logistics-collector/pull/62#pullrequestreview-5817305621), bb055 | #61 → связанная ветка → PR62, без closing |
| #64 | [runtime4a7b](https://github.com/andreigkuznetsov/max-logistics-collector/pull/64#issuecomment-6760032258), [исправление66на1503712](https://github.com/andreigkuznetsov/max-logistics-collector/pull/64#pullrequestreview-5839344263):53passed, только локально | #63 → связанная ветка → PR64; к66обычнаяRefs, новыхclosingнет |

#67 уже MERGED и фактически связан с completed #57 через closingIssuesReferences;
linkedBranches пуст. Критерии #57 — документы/статусы, не реализация всех R01–R22.
#41/#46/#28/#29/#20/#58/#63
и другие многоэтапные задачи этим не завершаются. Для #59/#60 не повторять
отклонённый API и не добавлять closing-reference к незавершённым #58/#41.

При подготовке видимые branchProtectionRules пусты, у открытых PR не было inline
threads и checks; COMMENTED/обычные отчёты — не формальный APPROVED и не новый
зелёный runtime-прогон. REST-защиты/rulesets ограничены403, настройки не менялись.
Перед каждым merge заново сверить main/base/head/обязательные checks/замечания,
Development и точное независимое ревью. Использовать обычный merge без bypass.

## Учёт аудита и следующий шаг

Последний завершённый общий аудит проверил `c1feb5b3b67f9a9335ac083ba389e70f5186ce49`.
Фактические first-parent merge-diff до нынешнего #53: #37/#22/#45 — рабочие (**3**),
#38/#36/#40/#43/#44/#49/#51/#67 — документы (0). Прямых first-parent commits нет.
#67 даёт0; #53 — рабочий код/optional dependency и после merge учитывается один
раз: ожидаемый счётчик **4**. История не обнуляется scoped-проверками v3/v4/состояний.

1. Документационные #51/#67 уже слиты. Пользователь разрешил подготовить и слить
   только #53 после проверки итогового SHA; runtime/Store прототипа и требования
   проверяются раздельно, MAX и пользовательские данные не открываются.
2. Следующий атомарный шаг после #53 — #55: обычным merge согласовать новую main
   и документы, направить PR в main вместо ветки уже завершённого #53, проверить
   фактический итоговый diff и независимое ревью нового SHA.
   #55 здесь не меняется и не сливается. После #53 счётчик4, после возможного #55 —5.
3. До следующего рабочего merge #59 нужен завершённый общий аудит фактического
   интегрированного состояния после #55. Далее #59→#60→#62→#64 с проверкой баз,
   точных SHA и досрочных оснований схемы/состояний. Перед релизом — точный release SHA.
4. #66 больше не прежний красный тестовый барьер. #56/#65 сохраняют исходный
   неблокирующий статус; #47 — неустановленные deadline причины. Восемь UUID,
   историческое emoji-различие и полнота остаются [отдельными ограничениями](remaining-evidence.md).

Разрешение пользователя относится только к #53; план не разрешает merge остальных PR, снятие их draft, закрытие многоэтапных задач,
изменение пользовательских данных или новый MAX. Coverage unknown; регулярный
сбор не принят, предварительный реестр не статистика нарушений.

## Точные препятствия следующего #55

Read-only merge-tree нового дерева #53 с неизменным head #55 f582cd8 подтвердил
конфликты только документов: `docs/audit-log.md`, `docs/message-register.md`.
Рабочие файлы/refs #55 не менялись. Перед его следующим merge нужно включить
новую main, согласовать эти документы с R01–R22, сменить base PR на main и
проверить итоговый SHA независимо. Старое ревью f582 не покрывает этот будущий
merge-result. Схема v3 требует сохранения досрочной системной проверки/ограничений;
пятый рабочий PR не обнуляет счётчик и не отменяет общий аудит перед следующим.
