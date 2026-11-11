# Обогащение существующего набора авторами через «Ответить»

Один шаг PR #45 / #41: подтвердить авторов уже сохранённых сообщений и повторить
чтение. Аналитика, отчёты, регулярный обход периода и поиск профилей не входят.
Минимальный отдельный опыт подтвердил два чтения имени для одного source key,
совпадение результатов и два закрытия панели. Он не подтверждает весь набор.

## Контракт браузера

`ReplyAuthorResolver` использует существующий `BrowserAdapter`: текущий чат,
прокрутку и `_copy_key` с nonce clipboard, полным chat ID и закреплённой карточкой.
Текст служит только предварительным фильтром. Все совпадающие кандидаты проверяются
свежими ссылками; неоднозначный source key, потеря/замена карточки и неизвестный
результат ввода останавливают запуск. После UI-перехода старые handles не используются.

Собственное имя: только header основной bubbleContent, не вложенной цитаты.
Вложенные обёртки `.name` считаются одним элементом; при отсутствии однозначного
имени используется отдельная кнопка карточки `aria-label="Ответить"` с
`#icon_reply_fill`. В меню многоточия пункта «Ответить» нет — это установлено
по реальному сохранённому DOM, а не предположению о тайм-ауте.

До взаимодействия обязательны пустой единственный видимый lexical editor
(`contenteditable=""` и `"true"` равнозначны), отсутствие файлов/preview,
активного ответа и неподтверждённых ветвей composer. Пробел/невидимый символ
считается пользовательским текстом. Такие данные не очищаются.

Имя читается из уникальной панели внутри `[data-testid="composer"]`, цитата
сверяется с подтверждённой карточкой. В самой панели нет независимого source ID:
принадлежность доказывает последовательность «свежий key → кнопка той же
подключённой карточки → соответствующая цитата», а не один текст.
Крестик без aria-label ищется только внутри этой панели по `button.close` и
`#icon_cross`. Имя принимается лишь после успешного закрытия и проверки пустого
редактора/целевого чата. Недоступная кнопка или пустое имя допускают unknown и
переход дальше только после безопасной проверки состояния. Неверная цитата,
неоднозначность панели, отказ закрытия и неизвестный input outcome — остановка.

Диагностика приватная: счётчики, существенные атрибуты, ограниченные DOM-фрагменты,
полный call log до закрытия браузера; файлы отдельны для каждого сообщения/прохода.
Снимки копирования фиксируются во время операции, но записываются на диск после
неё, без увеличения общего бюджета. Исходный HTML пользователя не включается в Git.

## Store и backup

В v1 допустимы только message_header/profile/group_continuation. Новое значение
`reply_panel` добавлено явным совместимым расширением v2: имена колонок, таблиц,
payload contract_version=1 и правила merge не меняются. Новые пустые БД по умолчанию
остаются v1; старые БД/копии читаются без миграции. Старый код v1 откажется открывать
v2, что предпочтительнее неверного чтения нового источника.

Публичный managed API `enable_reply_authors(new_backup_path)` сначала создаёт
штатную согласованную B1-копию, проверяет её digest/history и readonly reopen,
затем публичными readers сравнивает runs/observations. При ошибке копии запись
в исходник не начинается. Расширение CHECK проходит одной транзакцией с проверкой
сохранности всех строк message_versions и FK; при сбое откат. Активные runs
препятствуют миграции. Backup-каталог и READY/активация B5 сохраняют фактическую
версию 1 или 2; версия manifest сверяется с БД. Автоматического downgrade нет.

`enrich_pass` записывает только author-only observations через `Store.observe`:
text absent, без message_time/source_edit. Новое имя создаёт версию обогащения;
это не редактирование исходного сообщения. Известное имя merge не заменяет,
конфликт сохраняется явно. Повтор того же имени — no_change, только новое
наблюдение. Каждое принятое наблюдение коммитится отдельно; поздний UI-сбой
не откатывает предыдущие сообщения. При неопределённом Store outcome нет
автоматического повторения записи или восстановления.

```mermaid
flowchart TD
  A[Публичный снимок существующего набора] --> B[B1 backup и публичное чтение копии]
  B --> C[Явное расширение v2]
  C --> D[Чат и key по свежей ссылке]
  D --> E{Однозначный собственный header?}
  E -->|Да| G[AuthorReading message_header]
  E -->|Нет| F[Своя Reply-кнопка → имя и цитата → закрытие]
  F -->|Состояние безопасно| H[AuthorReading reply_panel или unknown с причиной]
  F -->|Неопределённость| X[Остановка; принятые записи сохранены]
  G --> I[Store.observe: только автор]
  H --> I
  I --> J[Новый независимый проход того же набора]
  J --> K[Reopen и публичное сравнение]
```

## Приёмка и ограничения

Синтетические проверки: отсутствие имени, вложенные name/чужая цитата, одинаковый
текст разных keys, повтор, перерисовка, неоднозначность, отказ close, черновик,
unknown с безопасным продолжением, backup failure, rollback, B5 v2 и reopen.
Фактический результат двух проходов приведён ниже; он относится только к сохранённому набору.

`python -m max_logistics_collector.reply_author_session` принимает явно заданные
root/browser-root/reviewed source SHA. До 3 запусков по общим receipts, не по SHA;
600 секунд, навигация 60 секунд, 40 прокруток суммарно, максимум 100 карточек окна.
Два прохода одного сохранённого набора; авторизация/CAPTCHA/2FA вручную, ожидание
не входит в бюджет. Текст не вводится даже в поиск; если имеющихся переходов
недостаточно, безопасная остановка. Завершённый attempt-01 не используется.

Пять прежних deadline failures на 5f81 остаются отдельными неустранёнными фактами.
В первой новой локальной серии был один clipboard_deadline_exceeded до input;
повтор без изменения тайм-аутов прошёл. Причина вариации не установлена.
Успешный новый проход не объявляет эти ошибки устранёнными. Coverage unknown,
ручная сверка авторов pending. После этого шага доработка авторов останавливается.

## Перепроверка после независимого ревью

На первом SHA fc20da2 независимые проверки выявили три UI-блокера (неизвестный
editor при активной панели, потеря заголовка чата, черновик между hover и Reply),
а также неучтённое соединение публичного reopen backup и небезопасный вывод CLI.
Исправления независимо перепроверены на df317458 и затем на 4af507d до реальных записей.

Guard единственного редактируемого composer действует и при открытой панели;
заголовок чата проверяется явно с исключением заголовка самой панели. Непосредственно
перед Reply/Close состояние проверяется повторно. Новый черновик не очищается,
неизвестное состояние не пытается «исправить» нажатием крестика. Публичный reader
backup обёрнут штатным owner-managed соединением: неподтверждённый close удерживает
gate/pin до явного завершения cleanup. CLI не выводит raw traceback/аргументы и
отклоняет DEBUG/PWDEBUG до браузера; полный call log сохраняется приватно.

Первый системный прогон аудитора: 639 passed, 1 setup error при подготовке
restore activation через publish_backup; отдельный повтор того же теста прошёл.
Причина первичного CatalogError не установлена; это не доказательство исправления.


### First production attempt and literal quote comparison

The first production attempt on `df317458c8c971af0e779ff8a41d655fc574ed12`
committed one confirmed author, then stopped on the next reply quote mismatch.
Public reopen retained 14 messages, 31 observations and 15 versions (3 known
and 11 unknown authors). The verified pre-write backup retains the baseline
14 messages, 30 observations, 14 versions, 2 known and 12 unknown authors.
No second pass started. These are partial results, not completion.

Offline inspection of the saved actual panel reproduced the cause: DOM
`textContent` retained the literal newline and matched the saved message,
while rendered `innerText` collapsed it. Quote comparisons now use literal
`textContent` with only the existing outer trim; internal whitespace is not
normalized. Diagnostics retain both raw and rendered readings. The fresh
message link, same-card input and empty-editor guards remain mandatory.
Synthetic multiline tests reproduce the previous refusal, cover safe closing
with and without a name, and reject a genuinely different raw quote.
This finding does not resolve the five historical deadline failures.


## Production result and acceptance boundaries ? 2026-11-07

Runtime SHA: `4af507d1435a57eea43249b5d074dfab172d61c5`.
Both independent reviewers approved this exact SHA before the second real launch.
Two of the authorized three launches were used; the third was not needed.
The second launch automatically opened the target chat and confirmed its full ID
with a fresh message link. No manual chat selection, profile author lookup,
typing or sending was used. Its two independent reads each processed all 14
saved keys. Each of the 12 reply-panel names was read in both passes and matched
the saved name; both own-header names remained unchanged. Every accepted reply
reading passed scoped close and the empty-editor/target-chat checks.

| Metric | Before this task | After both launches |
| --- | ---: | ---: |
| Unique messages in the saved set | 14 | 14 |
| Observations | 30 | 59 |
| Versions | 14 | 26 |
| Confirmed authors | 2 | 14 |
| Unknown authors | 12 | 0 |

Sources: 2 existing `message_header`, 12 confirmed `reply_panel`. There are no
remaining unknown reasons in this set. Launch 1 retained one committed
observation in a failed run. Launch 2 completed two succeeded runs with 14
observations each: first pass 11 updated / 3 no_change, second pass 14 no_change.
Thus the task added 29 observations and exactly 12 enrichment versions; repeat
reading created neither duplicate messages nor extra versions. No author
conflicts were returned. New author knowledge does not mean source editing:
original texts, message times, known names and content/source-edit metadata
were explicitly compared and preserved.

Native backups were verified before writes. Public Store reopen checked the
final snapshot, previous runs/observations and version prefixes. A separate
public reread confirmed the aggregate task counts, sources and repeat outcomes.
The browser closed normally. The private 14-row HTML/JSON comparison includes
message links, before/after names, source, both outcomes and unknown reason;
manual author review was pending at runtime-report creation (subsequently accepted below). No private names, links, DOM or traces
are part of repository/public evidence.

Own checks on 4af507d: 30 targeted tests passed in 43.87 s; before the fix two
multiline scenarios failed on the old implementation. Independent UI reviewer:
30 passed in 59.33 s plus two wrong-quote mutation probes. Independent system
reviewer: 30 passed in 52.87 s. Earlier broad runs remain attributed to their
actual earlier SHA; they are not relabelled as final-head tests. Subsequent
result-documentation changes do not alter runtime code and require exact-head
independent confirmation.

Coverage remains `unknown`; no period-completeness claim follows from author
enrichment or matching passes. Prior user confirmation concerns presence of
this 14-message set only, not manual author acceptance. Virtualized traversal
outside this bounded successful set remains unproven. The five historical
deadline failures and the earlier isolated system-test CatalogError remain
unexplained, not repaired by this success. Author development stops after this
step; the next separately scoped task is the first report. No merge or Issue
closure is authorized by these results.


## Subsequent manual acceptance — 2026-11-07

The user manually compared all 14 saved authors with the chat and confirmed
all names correct, with no discrepancies. Manual author review for this exact
set is now accepted. Earlier pending markers describe the state at run/report
creation and are retained as history; no observation payload is rewritten.
Coverage stays unknown. No additional MAX launch was used for this acceptance.
The author step is complete and stops here. Overall PR readiness, the historical
five deadline failures and unfulfilled #41 criteria are assessed in
[the acceptance record](pr45-acceptance.md).

## Subsequent textless-author provenance contract

The historical 14-message result above is unchanged. The later recovery-enabled
path for a message without own text uses the separately documented
[native Reply causal chain](reply-causality.md): no old panel, verified native
command on the freshly identified card, one new panel, safe close, and the same
full key on the same physical card after close. It does not compare absent text
or infer identity from an author's name or media preview. Its synthetic and
real results are reported independently from the accepted historical set.
