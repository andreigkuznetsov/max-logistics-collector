> **Архив, не действующие требования или план.** Исходный документ из commit
> `ee85c42e03e63e4bb49607f45a4c82c91bd4f3cc` сохранён ниже без изменения текста.
> Упрощение MVP от12.11.2026 заменяет конфликтующие правила.
> Текущие [R01–R22](analytics-reporting-requirements.md#требования-mvp),
> [статус](mvp-requirements-status.md) и [план](integration-plan.md).

# Порядок интеграции после Store v4

Актуально 11.11.2026: #59 слит обычным merge **02da317d057ada0d02ad1c3303d2b12291b148fd**.
Его дерево равно проверенному **7a5ba199123af7ded5d2d3fa447c5806fadac251**; исходный
общий аудит79на7f11 и независимая приёмка fix80 сохранены в отчётах/журнале.
Документационный #81 обновляется из этой main; его итоговый merge и закрытия79/80
проверяются [записью приёмки](https://github.com/andreigkuznetsov/max-logistics-collector/issues/79#issuecomment-6791100241).
От checked-point79=7f11 счётчик **1** (#59); #81 только документы,0. Новый аудит
по числовому порогу не наступил; досрочные основания и exact release SHA сохраняются.

## Подготовка #60

Актуальная подготовка 11.11.2026: [scope, результаты и условия](pr60-integration.md).
В этой ветке выполнено обновление к main c61727d2; base PR переводится в main.
Прежняя постановка ниже сохранена как входной план. По фактической delta требуется
[общий аудит #82](https://github.com/andreigkuznetsov/max-logistics-collector/issues/82)
до merge60; scoped review его не заменяет. #62/#64 не менялись.

В этом этапе #60/#62/#64 не менялись. Точный head #60 остаётся
06c7417eeec003e02ad4e8d691b43843eca73173, текущий base feat/reply-links;
closing/Development к #41 отсутствует по прежнему пользовательскому ограничению.

1. Начать с чистого отдельного worktree и свежей main после обоих merge. Обновить
   ветку60 обычным merge, сохранить все добавки audit-log, затем сменить base PR в main.
   Проверить итоговый diff именно к main, а не к устаревшему093dd0f.
2. Сохранить #71/B5 durable-state guard, #72/pinned native ownership,
   #73/final author full-key association и #80/post-recheck auth/composer/chat guard
   в обоих quote-путях. Исходный diff60 меняет max_browser/reply_author/history_reply:
   textless expected_text/find должен сохранить allow_scroll=False/diagnostic_prefix,
   same physical card/full-key recheck и запрет replay неопределённого input.
3. Проверить новые traversal/window_observer/quiet/deadline состояния, bounded
   остановки без ложного complete, textless/card reuse, повтор/reopen/историю/backup,
   graph-node limits и детерминированный порядок входящих текстов/ссылок в Excel.
   Содержательные tests/test_full_history.py и tests/test_history_scale.py и затронутые guard-регрессии —
   synthetic/TEMP; результаты79 использовать только в неизменённых границах.
4. Оставить #41 и #58 открытыми: отсутствие новой карточки/тихий DOM не доказывает
   newest/oldest/полноту, no_quote не доказывает отсутствия входящих ответов.
   Обычные Refs сохранить; потенциально закрывающую связь не добавлять без
   подтверждённого отключения автозакрытия/согласованного исключения.
5. Зафиксировать границы ограниченного прототипа, согласовать code/docs/R01–R22,
   получить независимое review нового exact SHA и всего finaldiff. Пересчитать
   фактические merge после7f11: возможный60 даст2, если других рабочих merge не будет.
   Новый модуль full_history и состояния обхода требуют отдельной оценки досрочного
   основания общего аудита; число2 само по себе не освобождает от него.
6. Проверить checks/защиты/Development либо согласованное исключение/draft и получить
   отдельное разрешение на merge60. MAX в подготовку не включён без отдельного
   задания с конкретными лимитами; исторические806/156/#47 не переоцениваются.

## Историческая сверка 10.11.2026

Следующий прежний план сохранён как исторический срез до интеграции #55/#59;
его старые heads/barriers не являются текущим указанием повторить уже завершённый аудит.

### Интеграция каталога #55 и обязательный общий аудит (история)

Предсливная сверка #55 на 10.11.2026; база main `a801db2c05acdbf0185ca452a95f343781749388`.
#53 уже MERGED, #55 обновлён обычным merge main и направлен в main. R01–R22
сохраняются без изменений. Реальные806/806/156 — прежний MAX на4a7b, не новая
проверка и не текущий состав main. [Матрица](mvp-requirements-status.md) отдельно
показывает реально интегрированные возможности и незавершённый MVP.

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
head #53 теперь включён в интеграционный #55 обычным merge main;
новый #55 ещё не входит в #59 и его потомков — их потребуется обновить отдельно. При будущей интеграции сохранять историю обычным merge,
затем проверить следующий base и итоговый diff. Прямое слияние #64 не заменяет
приёмку всех этапов. Активные ветки/worktrees не переключались: оба документационных
merge подготовлены в отдельных detached worktree; исходные local refs сохранены.

| PR / назначение | Фактический base и head | Готовность / конкретное препятствие |
| --- | --- | --- |
| [#51](https://github.com/andreigkuznetsov/max-logistics-collector/pull/51), журнал | base до merge: main eeacf85b; проверенный head `feaa508fcd6c2fa00ce80d35219153c3b15c4669`; merge `078e9893fc2ff2fa873d989521c2165966739577` | **MERGED**. Весь журнал main и 69 исторических строк сохранены; #50 completed. Старый конфликт со сведениями #49 разрешён без удаления записей |
| [#53](https://github.com/andreigkuznetsov/max-logistics-collector/pull/53), реестр | MERGED `a801db2c05acdbf0185ca452a95f343781749388`, проверенный runtime7659973 | Узкий этап #52 completed, не весь MVP; текущие согласованные требования сохранены |
| [#55](https://github.com/andreigkuznetsov/max-logistics-collector/pull/55), каталог/год | база main `a801db2c05acdbf0185ca452a95f343781749388`; код/тесты совпадают сf582, итоговый head публикуется в PR | Два документа согласованы; обычный merge разрешён только после новых проверок, независимого ревью точного SHA и gates. После merge это пятый рабочий PR |
| [#59](https://github.com/andreigkuznetsov/max-logistics-collector/pull/59), Store v4/Excel | исходная ветка #55 → `093dd0f59236fa9c0d00f48e2669c36974303473` | До его интеграции обязателен завершённый общий аудит после пятого рабочего PR; затем новая main/конфликты/base в main/новое ревью. Draft и отсутствие Development к58 сохранены |
| [#60](https://github.com/andreigkuznetsov/max-logistics-collector/pull/60), обход истории | `feat/reply-links` @093dd0f → `06c7417eeec003e02ad4e8d691b43843eca73173` | #59 и draft. Полнота истории не доказана; возможна интеграция только как ограниченного прототипа, #41 остаётся открытой |
| [#62](https://github.com/andreigkuznetsov/max-logistics-collector/pull/62), предварительные записи | `feat/full-chat-history` @06c7417 → `bb055c6d7562df4900aae055620bc5abbe6b2716` | #60 и draft. Старые UUID после закрытия браузера автоматически не связываются |
| [#64](https://github.com/andreigkuznetsov/max-logistics-collector/pull/64), восстановление/обогащение | `feat/provisional-menu-failures` @bb055c6 → `1503712a016d45f5590b27670c4478408de31bed` | #62, draft, аудит/новые базы. #66 локально исправлена: независимые53passed, src совпадает с runtime4a7b; это scoped-проверка, не новый общий аудит или MAX |

Исторические конфликты #53 разрешены и интегрированы. Нынешние audit-log/message-register конфликты #55 также согласованы с актуальной main; старые упоминания конфликтующего #51 оставлены только как история.

Ранее сохранённый baseRefOid #51 был30fea492, хотя baseRef.target уже указывал на
main eeacf85b; это исторический снимок, не удаление политики. Слияние #51 имеет
родителей eeacf85b и проверенный feaa508. Полные прежние описания и независимые
отчёты сохранены, нынешние русские описания не заменяют их исторические результаты.

## Ревью, checks и Development

| PR | Точное ревью / ограничения охвата | Development |
| --- | --- | --- |
| #51 | [feaa508](https://github.com/andreigkuznetsov/max-logistics-collector/pull/51#pullrequestreview-5839631432), проверены обе записи/счётчик/ссылки; обычный merge выполнен | После merge closingIssuesReferences → #50, completed; проверить свежим API |
| #53 | [7659973](https://github.com/andreigkuznetsov/max-logistics-collector/pull/53#pullrequestreview-5840264571), обычный merge выполнен | После merge closing53→52/completed подтверждена |
| #55 | [исходныйf582](https://github.com/andreigkuznetsov/max-logistics-collector/pull/55#pullrequestreview-5814629578) и ранние v3/system отчёты сохранены; новый точный отчёт публикуется перед merge | closing-reference к54; после merge проверить |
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
До #55 фактические рабочие merge — #37/#22/#45/#53 (**4**), документы
#38/#36/#40/#43/#44/#49/#51/#67 дают0; прямых first-parent commits нет.
#55 содержит рабочий код/схему и учитывается один раз: после merge **5**.
История не обнуляется ранним v3 или scoped-ревью. Пользователь разрешил только #55.

Перед следующим рабочим PR/этапом, включая #59, нужен завершённый
[общий аудит #68](https://github.com/andreigkuznetsov/max-logistics-collector/issues/68) фактической интегрированной main.
Его предложенный охват — весь runtime/CLI и взаимодействия Store v1/v2/v3,
managed gate/приватность/ресурсы, B1–B5/restore/running recovery, импорт/история,
год±10 и Excel, существующий браузерный прототип на обезличенных фикстурах,
актуальные требования/ограничения и известные #47/#56. Открытые #59/#60/#62/#64
не считать кодом main. Сам аудит сейчас не выполняется; Issue/план не результат.
Baseline меняется только после независимого полного отчёта на точном commit.

Досрочные основания схемы/состояний и точный release SHA сохраняются. Старый
завершённый v3-audit и его финальная перепроверка относятся к своим SHA;
нынешний источник кода f582 неизменён, но его интеграция проходит новое ревью.
Исправления выявленных аудитом блокеров разрешаются отдельными Issue/PR с ревью.

После аудита будущему #59 понадобятся обычный merge новой main, согласование
документов/явная схема v4, base в main и независимое ревью нового SHA; draft и
отсутствующая Development-связь #58 не исчезают автоматически. Далее #60/#62/#64
со сверкой каждой базы. #56/#65 сохраняют исходный неблокирующий статус; #47 —
неустановленные deadline причины. [8UUID/emoji/полнота](remaining-evidence.md)
остаются ограничениями. Coverageunknown и регулярный сбор не приняты.

MAX, реальные справочники/БД/профили/Excel не открываются и не меняются.
Остальные PR и многоэтапные Issue этим шагом не сливаются/не закрываются.
