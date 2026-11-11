# Подготовка #64 поверх исправленного #62 — 11.11.2026

Основная main4186605d469ecbe6990bf04bc4fa7ed4cba4597a содержит только разрешённый
merge60. База этого отдельного PR — подготовленный62
f33d1afae53a3d7ea9c4055fe248171fbd8396ea, original64
1503712a016d45f5590b27670c4478408de31bed. Только локальная интеграция, без
GitHubmerge62/64. Исходные исторические отчёты/попытки806/156/#66 не переписаны.
[Общий84](https://github.com/andreigkuznetsov/max-logistics-collector/issues/84)
проверяет отдельно intermediate62 и exact final/integration64; proof одного
не подменяет другое. [Исторические806](https://github.com/andreigkuznetsov/max-logistics-collector/issues/83)
ждут интеграции исправленной цепочки и отдельно разрешённой приёмки.

## Границы и сохранение защиты

Новые64механизмы: state-aware≤3attempts, probe фактического эффекта/owned restore,
copy/popover diagnostics, native quote safehit/proof, textless/minute addressed
lookup, causal reply reading, emoji/service messages, headless admission и
явное resume/partial progress. Это не scheduler, полный source enumeration,
подтверждённая полнотаMAX, автоматическая статистика нарушений или весь MVP.
NormativeR01–R22/Store/schema/B5/старыеauditblobs неизменны кбазе62.

Main71 durable uncertainty и62primary-exception cleanupfix сохранены.62журнал
не угадывает IDs; старыеUUID не превращены в реальныеmessage IDs. Main72
capture-before-input witness совмещён с64CopyDialogGuard: same pinned card,
trusted owned pointer/click, alias trigger/inputCompleted, native descendants,
изолированные retries. Неопределённый/unwitnessed native результат глобально
останавливается, отсутствие событий не считается доказательством отсутствия ввода.
Положительно наблюдённый выполненныйtrigger послеtimeout можно продолжить без
повторного открытия. Сброс witness между разрешёнными попытками сбрасывает всеflags.

Main73 final full-key/same physical author association добавлена в legacy И
recoveryheader/panel/textless пути. Source handle остаётся только свидетелем
identity до close/re-enumeration; результат другого connected/replaced объекта
не принимается. No-scroll recheck имеет отдельный diagnostic_prefix/targetlost;
начальный addressed lookup сохраняет≤3попытки отсутствующего ещёнеподтверждённого
объекта. Pending/authorunknown не становятся сохранённым чужим author.

Main80 recheck +auth/composer/chat после finalcopy сохранены перед quoteinput;
calibration source изmain сохранён, sharedrelation использует expected_time
дляtextless full-key checks. Native InputEvidence начинается ПОСЛЕ этих
копирований: menuevents нельзя выдать за quoteproof. Unexpectedhighlight до
nativequote отвергается сразу, не используется как принадлежащий результат.
Destination держится одним capturedhandle и подтверждается двумя свежими
собственными ключами; ниpreviewtext, ниposition не identity.

## Диагнозы и проверки текущего этапа

Исходный recovery64 без73дал4failed/2passed новогонаборa: двасценария принимали
чужогоавтора послеconnectedreuse, дваположительныхне имелиfinalproof. После
переноса guards45casesпрошли,3безопасныхотказаимелидругойlegacyreason; после
сохранения legacyreason/targetlost семантики затронутые10прошли. Это отдельные
прогоны, не один суммарныйpass. Первые/неудачные раунды сохранены.

Группа новых64механизмов первоначально остановлена после конкретных диагнозов;
частичные логи не считаются полным прогоном. Production strictclock parser
верно находил2clocknodes: history_replyfixture после66 уже добавлялаtime/day,
full_historyfixture добавляла их ещёраз. Удалено только дублирование setup,
реальный parser/count/safety не ослаблены. Old document-capture callbacks,
скрывавшие nativeclick от72, заменены effect handler самогоownedtrigger;
новый negativecase unownedpopover по-прежнему запрещён. Диагностическиеasserts
теперь требуют полные2nativecycles(trigger+copy), не прежнийнеполныйcapture.

Конкретный repro неизвестногоinput: при блокировке всех pointer/click witnesses
старый recovery64 делал3слепых попытки и продолжалсpending. Новый globalrefusal
дал4passed (обаunwitnessedварианта +2положительныхtimeoutaftereffect). Capture
bridge не ослабляется ради старыхfixtures; найденная при синтезе неверная JS
ссылка trigger исправлена на фактически подтверждённый buttons[0].

После добавления обязательного full-key recheck quoteowner с прежним бюджетом
одного primitive тратил attempt slice до последнего copy (диагностика7.65ms
доcopyitem) и оставлялнезавершённый переход. Теперь combinedbudget явно равен
(N+2)*primitivebudget: N — измеренные full-key checks начальногоlookup,
ещё1финальныйcopy и1quoteprimitive. Это не разрешение на дополнительныеattempts:
owner≤3, nestedhelpersone-shot, общийwall deadline не сбрасывается и ограничивает
combinedbudget. Событиеquote_transition_budget сохраняет расчёт; oldR47MAX
причиныэтимнеустановлены. Номинальныйauthorunknown→независимыйquote и3неуспешных
nativequoteattempts дали2passed на уточнённом бюджете.

New text/variants/service/diagnostics/nativehitгруппа:97passed/4failed; после
установленных fixture/initiallookup/synthetichoverdiagnoses affectedcases
перепроверяются отдельно, successful97 не повторяются без другойdelta.
Headless/resume→Store/reopen группа10passed. Окончательные результаты, exact
SHA и независимоеreview публикуются в PR64; эти числа не заменяют будущий общий84.
Все inputs новыеsyntheticTEMP/localrequests; MAX/userdata/исторические806 не открывались.

## Условия последовательного слияния

Независимое review каждогоfinalhead, положительныйgeneral84промежуточного62
и конечногоintegration64, полныйfinaldiff/SHA/tree/fingerprint и freshchecks
обязательны.64вGitHub пока зависитответки62. После разрешённого вбудущемmerge62
егоbase надо перевести наmain и сверить новыйdiff/closingsemantics; если
рабочийtree изменится — соразмерная independentперепроверка, не переименование
старогоproof. Нельзя merge64вfeaturebase в обход последовательности.

User сейчас НЕ разрешилmerge62/64.41/58OPEN,Refsсохранены; автозакрытие
неподтверждено, потенциальноclosingсвязи не добавляются. Существующая63→64ветка
проверяется read-only; припреобразованиипослесменыbase должнабытьснятаопасная
closingreference,какдля61→62,безизмененияsettings. Countersнеобнулятьпланом:
mainпосле60=1от82checked49; новые84кандидатыпока внеmain и будутобоснованывотчёте.
