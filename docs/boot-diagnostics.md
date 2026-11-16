# Диагностика остановки загрузки и protocol-вызовов (#121)

## Действующие условия после отдельного изменения задания 16.11.2026

Прежний cap4 отменён пользователем. Старые политики/попытки/отчёты сохраняются,
новая format2 directed_recovery policy не задаёт заранее общий счётчик попыток.
Каждая попытка требует pinned source/config, backup и конкретный fix либо новую
проверяемую гипотезу с changed_conditions; одинаковый безрезультатный повтор
не допускается. Auth/cancel требуют остановки для оператора. Межпроцессный lock,
append-only история, proof/result hashes, supervisor watchdog и отмена сохранены.
Устаревшие ограничения следующих исторических разделов не являются новым допуском.

Рабочий путь сверён с main d8d5601 и сохранёнными launch/report:
full_history a7f9f66 сохранил219, продолжения c2d9ee довели до237 и796;
адресные8789e21 добавили8, bc36482 добавил2 (804→806). Поздний4a7 обрабатывал
существующие данные. Это не один первоначальный сбор806. Старый CLI full_history
не имел флагов всех этих параметров; они передавались execute из операционного
Python worker. Main start-desktop/start-offline сами MAX не собирают.

Переиспользуются текущие SafeReplyAdapter/BrowserAdapter.read_pass, ChatNavigator,
native copy/fresh-link и run_ui. Убран навязанный adapter cap1500ms и временный
workaround8:1:1. Восстановлены подтверждённые рабочие30s operation,90s navigation,
15s history transition,3 recovery attempts. Конечный бюджет выбранного часа1800s
вместо старых7200s полного обхода/обогащения. Scroll200 вместо8 нужен для достижения
предыдущего дня; unique40/copy50 пока сохраняются. Все ожидания clipped одним
исходным session deadline, watchdog/reap остаются. Будущие изменения counters
требуют наблюдаемой необходимости, а не запуска идентичного эксперимента.

Тот же adapter/read_pass применяется в MaxSource обновления. Отдельный старый
read_windows не является новым рабочим сборщиком. Не запускаются авторы/цитаты/
историческая перепроверка83 или полная история. Сохраняются только наблюдения
выбранного периода через существующий execute/Store путь и действующие решения.
Неподтверждённая полнота остаётся unknown и не выдаётся за ошибку чтения отдельной
карточки. Нулевой результат без достаточных границ не является доказанным пустым
периодом. Native screenshots/raw evidence не публикуются.

После live-05 свежая ссылка подтвердила чат, но чтение остановилось на
unsupported_meta_structure. Перед следующим опытом newest подготавливается
прежним _seek_newest, затем используется существующий адресный read_pass без
повторной подготовки: он отбрасывает посторонние дни до извлечения полей.
Неизвестная структура выбранного дня по-прежнему останавливает чтение.
Существующий bounded private clock_failure сохраняет её meta-фрагмент и день
для локального разбора; публичная telemetry не получает текст карточки.

Исторические условия первоначальной подготовки (заменены разделом выше):
это отдельное зависимое изменение от PR119/a9c1ea0. Оно не запускает MAX,
не меняет 300s/8scroll/40unique/50copy. Новые живые попытки требуют явного
разрешения пользователя и отдельного pinned допуска, описанного ниже.
Покрытие диагностического источника остаётся unknown. #121 не является
подтверждением готовности реального чата или полноты периода.

## Что записывается

Worker сообщает begin/end/error фаз admission, проверки настроек, collection,
driver start, browser launch, context setup, page create, регистрации observers,
navigation, readiness wait, preflight, чтения, ожидания перехода истории,
browser close и driver stop. Supervisor отдельно отмечает setup/spawn/admission,
supervision, запрос остановки, закрытие собственного Job и bounded reap.

Прокси публичных синхронных объектов Playwright пишет начало и завершение SDK
операции (например Page.evaluate, Page.goto, ElementHandle.click), статическое
назначение вызова, monotonic time, длительность и остаток **одного исходного**
deadline. Аргументы, результаты и текст исключения не записываются. JSHandles
обратно разворачиваются перед передачей SDK; существующие проверки принадлежности
карточки, composer и fresh full chat key сохранены. Cached SDK properties не
являются новыми protocol-вызовами. Это трасса границ browser API; отдельные
внутренние wire/CDP сообщения SDK не обещаются.

В readiness добавляются только результаты уже необходимого наблюдения: counts,
visibility, совпадение заголовка (boolean), document.readyState/visibilityState.
Heartbeat после завершённых итераций отличает работавший цикл от давно начатого
незавершённого вызова. Состояние имеет собственный timestamp; оно не объявляется
актуальным DOM в момент последующего abort. Console/page errors и requestfailed
дают только числовые счётчики и whitelist resource type. Их text/stack, URL,
headers, failure string, cookies и токены не читаются.

Все labels приходят из кода. Чувствительные HTML/снимки прежних helpers остаются
только в приватном каталоге вне Git и никогда не копируются в публичный отчёт.
Существующий auth guard не снимает login/CAPTCHA/2FA.

## Почему наблюдение worker не блокирует выполнение

Worker пишет в фиксированное shared-memory кольцо 256 x 2048 bytes. Нет blocking
pipe/queue, feeder thread, ожидания mutex, записи файла или дополнительного
браузерного запроса для доставки telemetry. Один синхронный worker - единственный
писатель. Sequence/length/CRC и повторная проверка publication защищают от torn
frame при kill. Перезаписанные/повреждённые кадры явно считаются gaps. При gaps
нельзя выдавать отсутствие события за доказательство отсутствия действия.

Supervisor ограниченно забирает кольцо, хранит bounded journal (8000 последних
событий), историю основных фаз (256 событий), pending spans, последние начатый
и завершённый call, наблюдавшееся state, heartbeat и signals. Переполнение
помечается, последние доступные операции не превращаются в успешно завершённые.
Критический цикл supervisor не ждёт ни worker logger, ни browser, ни file IO.

Вспомогательные diagnostics helpers (capture, failure, flush, event и их IO)
имеют максимум 1s **внутри прежнего общего deadline**. Supervisor видит guard
deadline через то же кольцо и завершает только свой worker/Job при зависании
helper: diagnostic_timeout/unknown/inspection_required. Невозможно безопасно
«продолжить» после принудительно оборванного sync protocol-вызова, поэтому
останавливается вся попытка. Диагностика не ждёт в таком вызове весь300s.

Progress и финальный worker JSON также имеют короткий diagnostic guard.
Committed lower bound сначала передаётся через память и поэтому сохраняется
при зависании progress.json. Все filesystem probes/reads/persistence supervisor
выполняет отдельный owned IO process с собственным Job и bounded memory reply.
Управляющий parent не делает синхронных stat/read/write/fsync в цикле или
финализации. Cancel-file проверяется IO process с коротким guard.

Из исходного общего бюджета резервируется min(2s,25%) для остановки и сохранения:
это уменьшает время browser, а не добавляет время к300s. Preflight и финализация
IO ограничены2s, clipped тем же исходным deadline; filesystem hang приводит к
остановке IO Job, unknown/inspection_required и persistence_state=unconfirmed.
Если хранилище недоступно, durable результат не обещается: возвращаются сведения
из RAM, последний начатый IO call и факт неподтверждённого сохранения. RAM-события
при потере самого parent не являются durable журналом. Нет обещания точности
Windows до1ms; стоимость reap и финализации входит в elapsed_s возврата parent.

## Доверие к итоговому результату

worker-result.json и result.json имеют разных владельцев. Worker JSON не
переписывается supervisor; частичный/повреждённый файл сохраняется. IO process читает
его ограниченным размером, проверяет форму и запрещает complete/success в
диагностическом результате. Отсутствие/ошибка JSON, нештатный exit, diagnostic
timeout или общий deadline не мешают parent создать собственный unknown result
и telemetry.json при доступном хранилище. Подтверждённый progress переносится только как нижняя оценка
committed данных, не как окончательный счётчик всех операций.

У результата есть worker_result_state, worker_exitcode, worker_started/reaped,
termination_api_ok, inspection_required, last started/completed call, pending
spans и ages. Pending call после kill не помечается завершённым. Незавершённая
уборка worker не может получить completion attempt. Старые attempt/result/policy
не переписываются, limit-stop guard и общий cap4 сохраняются.

IO process сначала сохраняет telemetry и result (persistence_state=candidate),
затем io-receipt с hash результата и elapsed_after_result_commit_s. Только после
получения проверенного RAM acknowledgement parent разрешает completion seal.
Неподтверждённый результат не получает seal, а при зависании самого seal состояние
completion остаётся unconfirmed. Возврат parent содержит persistence_state=written
только при подтверждении fsync/rename результата и receipt; это не successful reading.
Elapsed в файле явно помечен before_result_commit, receipt отмечает время после
commit, возвращаемый elapsed_s включает IO/reap до supervisor_return. Pending IO
и его возраст доступны отдельно от последнего browser call.

Следующая отдельно разрешённая попытка сможет показать, например:

- worker не дошёл до browser launch, завис на driver/navigation или close;
- readiness loop отвечал и продолжал видеть0 или остановился внутри конкретного
  auth/state/pause SDK вызова;
- helper diagnostics сам перестал отвечать (короткий diagnostic_timeout);
- перед отказом были console/page/resource error signals без чувствительного
  содержимого;
- что известно по последнему срезу, а что потеряно/не завершено.

Это не устанавливает автоматически внутреннюю причину MAX или полный период.
Без необходимых свидетельств результат остаётся unknown; новой live-03 эта
доработка сама по себе не разрешает.

## Явный выбор чата после отдельного разрешения live-03

На продолжении от6074 пользователь разрешил существующий ChatNavigator для
выбора чата. Режим браузера, профиль, начальный URL, период и общий deadline
не меняются. Readiness допускает либо уже открытую целевую историю, либо
видимые строки существующего NavigationContract. Нет нового предположения,
что DOMContentLoaded или заставка означают готовность/отсутствие авторизации.

ChatNavigator.select_chat переиспользует прежний exact-title sidebar/search
путь без перехода по придуманному guide URL. Неоднозначное/отсутствующее имя,
auth, непустой composer, чужой full chat key, deadline и отмена останавливают
операцию. Уже открытый чат не выбирается повторно, но подтверждается свежей
ссылкой. Позиционирование offscreen строки расходует общий scroll counter;
каждая recovery copy attempt, включая навигацию, расходует общий copy counter.
Сохраняются native InputEvidence и строгая проверка fresh full MessageKey.
Навигация и ожидания используют тот же deadline, а её сохранение получает
прежний короткий diagnostic guard. Trace содержит только counts/boolean флаги:
list ready, selection started, target header/history ready, identity confirmed.
Raw navigation proof остаётся приватным. Остановка до выбора не доказывает,
что прежнее зависание было вызвано отсутствием навигации.

Append-only time_limit_authorization допускается только для03/04 и привязан
к номеру, новому source SHA, предыдущему result hash, явному user_instruction
и restart_from_chat_entry. Без него прежний limit guard продолжает действовать;
cancel/auth/scroll/copy/unique stops таким полем не разрешаются. Сохраняются
cap4, root lock, проверенные proofs и требование нового исправления. Пользователь
отдельно разрешил03;04 требует конкретной установленной причины и проверенного
адресного исправления, а не автоматического повтора или продолжения с cursor.

Live-03 дошла до списка/выбора/истории, но не подтвердила полный chat ID.
Capture установил attempt_remaining=0 при operation_remaining около734ms:
первая равная доля500ms истекла до native controls input. Это локальный copy
deadline, не общий300s и не доказанная причина старых остановок на заставке.
Для отдельно проверяемой04 только навигационное копирование получает доли8:1:1:
до1200ms первой попытке из тех же1500ms общего operation deadline, оставшиеся
300ms двум bounded попыткам. Общий deadline и максимум3attempts не меняются;
проверки/отказы не снимаются. После навигации прежняя настройка восстанавливается.
Другие операции по умолчанию сохраняют равные доли. Native latency regression
проверяет механизм на synthetic UI; это не гарантирует успеха в реальном MAX.

## Штатный разбор run80

Существует message_refresh.recover -> RunMaintenance.interrupt_runs. Он требует
явной выборки/confirm, registration stamp и maintenance gate, делает проверенную
копию перед изменением. Меняются только status и finished_at выбранной running
строки: interrupted. Coverage, reason, observations/versions и история решений
сохраняются. Поэтому исходный receipt.result=running остаётся историей, а новый
status=interrupted не объявляется успешным чтением. Ручной SQL, journal restore
или миграция не нужны.

Проверка выполняется на синтетическом fault с committed сообщением и на отдельной
копии фактического stand snapshot до применения к run80. До/после сравниваются
все18таблиц, source/profile/attempt fingerprints, integrity/FK и backups.
Дополнительно создаётся проверенная native SQLite copy после прерывания.

Важно: существующий B5 retry может вернуть ready без новой публикации, если
нет succeeded run с долгом. Это не доказательство, что latest содержит interrupted
метаданные или частичные commits. Не менять B5 контракт в #121 и не подставлять
фиктивный succeeded trigger. Отдельные verified before/after snapshots сохраняют
текущее состояние; каталог и его архив описываются отдельно. Это не завершает
задачу двух копий сразу после initial и не является restore-тестом.

Live-06 обработала30 DOM-карточек вне выбранного часа и завершилась
older_day_guide_reached,0 сохранённых. Это не свидетельство пустого часа:
в прежней записи окна отсутствовали сами разделители дат и позиция прокрутки.
Для следующего адресного опыта используется существующий bounded history_state
на настроенном day selector после newest, а прежняя scroll-операция возвращает
числовую геометрию до/после. Новых селекторов, действий или критерия полноты нет.

Live-07 сняла13/14ноября2026, «Вчера», «Сегодня» и нормальную положительную
геометрию scrollTop6130/scrollHeight6785/clientHeight655. Reverse-scroll не
подтвердился. Для проверки, какие времена выбранного дня отфильтровал reader,
его существующий event пишет day/local/in_period только после успешного
_read_card_recovering. Текст, автор, ключ и ссылка в событие не передаются;
это наблюдения чтения полей, не успешно сохранённые уникальные сообщения.

## Период после ручного контроля пользователя

Пользователь подтвердил вручную отсутствие сообщений15.11.2026 12:00–13:00
Москва. Это отдельное ручное свидетельство, не автоматическая DOM-полнота.
Следующий выбранный им период:13.11.2026 10:00–12:00 Москва; только он меняется
в stand settings, копии/режим/бюджеты прежние. Validate допускает оба явно
согласованных интервала для сохранения воспроизводимости старых попыток.

Независимая сверка уточнила:06=30/30 configured/outside,07/08=29/29. Отдельный
снимок wider openedChat показывал30raw, поэтому это ещё не доказанный пропуск.
В восстановленный reader переносится существующий raw/configured/busy guard
из прежнего read_windows. Один DOM-вызов одного history root сравнивает counts
и отдельно считает wrappers вне root. Unknown/busy останавливаютunknown;
неизвестная wrapper сохраняется существующим private history_state. Нет нового
traversal или предположения о новом типе карточек.

Live-09 односнимочно установила30raw/29configured/1unknown в том же history,
а private capture показал messageWrapper--control. Сохранённый HTML успешно
распознан уже существующим service_events.classify_control как members_added;
тот же классификатор применялся старым addressed_history. Guard учитывает только
строго распознанные service observations отдельно от сообщений, без выдуманного
message ID и без переноса участников/markup в counts. Неизвестные/обрезанные
структуры по-прежнему останавливаютunknown. Эти события не входят messages_read.
Исторический loader вне body не запрещает читать уже загруженные карточки
прежним reader; он не доказывает полноту. Loading внутри собственной карточки
по-прежнему запрещает её чтение. Это различение чтения и покрытия выбранного
периода, а не новый классификатор обычных сообщений.

Live-10 сохранила точный meta-only фрагмент13ноября: SPAN.text role=button
с одним непосредственным SPAN.edited «ред.» перед временем. Такой clock уже
описан и поддержан прежним TIME_PATTERN (docs/clock-failure-diagnostics.md),
но own_reading.metaOK ошибочно запрещал любые дочерние элементы clock.
Добавлена только эта подтверждённая топология: один edited-span без вложений,
точная метка, рольbutton. Часы разбирает прежний строгий parser; собственный
текст/подпись по-прежнему извлекаются из отдельного direct-own-slot. Произвольные,
двойные и вложенные метки не принимаются. Реальный meta-фрагмент остаётся
внеGit; local fixture использует синтетические цифры и не утверждает CSS MAX.

Live-11 правильно разобрала10:02 и получила свежий ключ, но diagnostic-only
veto implicit_copy_scroll остановил caller до прежней проверки fields/day:
scrollTop877→10335, scrollLeft/windowXY неизменны. Это изменение позиции,
не доказанная смена сообщения. Восстановлен прежний порядок BrowserAdapter:
fresh key → повторная проверка тех же own fields/day → observation. Изменение
вертикальной позиции history учитывается отдельным общим scroll-бюджетом и
private event; сдвиг остальных координат остаётся отказом. Природа изменения
(подгрузка/виртуализация) не объявляется установленной только по scrollTop.
Каждый такой copy с наблюдавшимся перемещением расходует одно дополнительное
позиционирование; счётчик не является числом всех DOM scroll events.
