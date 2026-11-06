Issue #7: [явное разрешение running и передача gate B5](run-recovery.md) реализованы отдельно; статус #19 и регулярная готовность требуют отдельной приёмки, не автозакрытия задачи.

# B5: управляемый сбор, backup и план повторного периода

Реализован синтетический координатор Issue #19 поверх P2/B1–B4.
SQLite-схема v1, информационный CLI и низкоуровневые Store/managed_open не изменены.
Регулярный браузерный сбор пока **не готов**: приёмка #3/B6 остаётся впереди;
библиотечное разрешение running по #7 уже реализовано отдельно в PR #30.
MAX, браузер, планировщик и E1 в этот этап не входят.
[Текущие статусы и границы проверок](implementation-status.md).

## API и владение ресурсами

```python
from datetime import timedelta
from max_logistics_collector.collection_workflow import managed_collection
from max_logistics_collector.storage import RunScope, RequestedPeriod

with managed_collection(storage_id, profile_dir=profile) as flow:
    state = flow.backup_status()
    # При backup_required: устранить причину и явно вызвать flow.retry_backup().
    run_id = flow.start_run(scope, 'browser', period)
    # Синтетический адаптер передаёт MessageObservation через flow.observe(...).
    outcome = flow.finish_run(run_id, 'succeeded', 'partial', 'synthetic basis')
    assert outcome.run.status == 'succeeded'
    # outcome.backup_state проверяется отдельно: published / failed / not_required.
```

managed_collection(storage_id, profile_dir=None, timeout=5, clock=None) захватывает
**один** gate через прежний managed_open; проверки descriptor/identity/schema/history
предшествуют открытию. Gate остаётся у P2 до подтверждённого закрытия всех соединений.
Нет вложенного session_gate при backup, планировании или переходе к сбору.
После выхода flow отозван. Ошибки тела и cleanup сохраняются по прежнему контракту
PendingManagedClose; при неподтверждённом close защита удерживается, явный bounded
retry_close выполняется владельцем. Сборщик мусора не является гарантией.

Методы flow:

- backup_status(timeout=30) → frozen BackupState(state, run_id,
  latest_backup_id, running_run_ids). State: initial_required / backup_required / ready.
- retry_backup(timeout=30) → B2 BackupPublication. Сначала проверяет сохранённый
  index и копии; ready возвращает подтверждение без нового копирования/ротации.
- start_run(scope, adapter, requested_period=None, timeout=30) → run_id.
  Initial выполняется до первого run. При задолженности после succeeded —
  BackupRequiredError, без автоматического обхода. Любой running в хранилище —
  UnresolvedRunError; возраст не проверяется, прерывание не выполняется.
- finish_run(run_id, status, coverage_status='unknown', coverage_reason=None,
  error_code=None, timeout=30) → frozen CollectionFinish(run, backup_state, publication).
  Допускает succeeded/failed. Параметры повтора обязаны совпадать с сохранённым
  завершением. Низкоуровневый Store.finish_run по-прежнему отвергает повтор;
  идемпотентность добавлена только этому координатору через get_run. Подтверждение
  повтора может ссылаться на текущий проверенный snapshot, содержащий run, если
  первоначальный backup уже вышел из ротации. Это не новая публикация.
- observe, get_run, get_message, list_versions, list_run_observations используют
  прежний публичный Store API. Новых SQL-операций записи сообщений нет.
- plan_recollection(scope, adapter, period, overlap, history_from=None)
  возвращает frozen RecollectionPlan без действий в MAX и без backup/переключения.

Unknown run и нарушения модели сохраняются как исключения, никогда не создают новый
run при retry. Неизвестный run_id после потерянного start_run решается отдельно #7;
координатор только отказывает при найденном running. Программный running_run_ids
не является доказательством активности/сбоя и не разрешает автоматическое завершение.

CollectionError — фиксированная диагностика без входных значений; BackupRequiredError
и UnresolvedRunError специализируют отказ допуска. ValidationError/RunStateError
используются для валидации/конфликта завершения. ManagedCleanupError и группы не
скрываются. Сырые исключения/группы, repr моделей, payload, coverage_reason, пути,
SQL-параметры и секреты не выводятся в логи; логирования и пользовательского CLI B5
пока нет. B6/#20 должен использовать allowlist, а не dump исключений.

Gate ждёт до timeout контекста. Каждая стадия проверки/backup получает положительный
конечный кооперативный timeout (по умолчанию 30 s); несколько стадий не обещают общий
30-секундный hard deadline. Зависший системный IO этим не прерывается. Поток владельца,
локальный fixed NTFS, один профиль/SID и закрытые сторонние клиенты — прежние условия.
Raw open_store, managed_open и прямые Store.start_run/finish_run не приобретают политику
B5 автоматически; будущий регулярный вызывающий модуль обязан использовать координатор.

## Устойчивое состояние допуска

Источники истины: рабочая БД и полностью проверенный B2 index/latest, не память процесса.
Для каждого succeeded сравнивается **вся строка runs**, включая SQL-ID, область,
adapter, started_at/finished_at, статус, период, coverage/reason/error, со строками
последнего проверенного snapshot. Сравнение чувствительно к регистру. Наличие run_id
само по себе недостаточно. Вызовы через публичный Store не изменяют терминальную
строку run; наблюдения записываются до finish. Прямые сторонние изменения SQL вне
контракта этим сравнением не легитимизируются.

Initial использует trigger=initial/run_id=None/status=None/coverage=unknown. Для
текущего полного descriptor сохраняется подтверждение реальной initial-публикации.
Существующий run-backup без такой initial не объявляется фиктивным initial.
После ротации initial не создаётся заново. После restore/rebind новое поколение
получает собственную initial; старый backup более позднего снимка не разрешает сбор
в восстановленной ранней копии. Storage ID сохраняется по B4, снимки не смешиваются.

Приватный каталог под тем же SID+SYSTEM DACL:
profile/collection-workflow/<storage_id>/<sha256 canonical descriptor>/.
Он не является active-path; store.json остаётся единственным выбором файла.

| Файл | Формат и смысл |
| --- | --- |
| initial-request.json | format=1, storage_id, descriptor_sha256. Пишется до первой попытки initial. После неудачи следующий start требует **явный** retry_backup. Не доказывает наличие копии |
| baseline.json | format=1, storage_id, descriptor_sha256, backup_id, manifest_sha256, index_generation. Публикуется только по проверенному current-generation initial; ссылка и её поколение обязаны соответствовать latest/previous либо позиции в retired_ids; для latest/previous дополнительно проверяется trigger=initial и source_generation. Подтверждает первоначальную публикацию, не заменяет проверки текущих копий |
| .initial-UUID.tmp / .baseline-UUID.tmp | Незавершённые записи. Не выбираются как готовые, сохраняются при отказе |

Файлы пишутся эксклюзивно через уникальный temp, flush/fsync и Windows rename без
перезаписи. Версии/ключи/JSON-типы/UUID/хеши/поколения проверяются; повреждённая
квитанция вызывает отказ. backup_status может завершить запись baseline по уже
проверенному initial после потери ответа; runs/сообщения он не изменяет.
Квитанция retired initial сохраняет факт прошлого успеха, но старые байты не нужны
для допуска: **текущий** latest каждый раз проверяется B2 целиком и сравнивается с БД.
Удаление/редактирование этих файлов не является поддерживаемым способом разблокировки.

| Событие | Следующее действие |
| --- | --- |
| До initial / первый вызов start | Создать initial, проверить, опубликовать, затем создавать run |
| Ошибка initial | Сохранить файлы, start блокируется; устранить причину и явно retry_backup |
| finish succeeded COMMIT | Сразу B1/B2 под тем же gate, при unknown/partial/complete |
| failed/interrupted/running | Не вызывают автоматическую ротацию; running отдельно блокирует новый run |
| Авария после COMMIT до backup | После restart succeeded отсутствует в snapshot → backup_required |
| Copy/validation/publication отказ до index | Run остаётся succeeded, outcome.backup_state=failed; старые копии сохраняются |
| Ответ после index потерян | Сначала повторная проверка index/копии; если run присутствует, published без второй ротации |
| Проверить исход публикации невозможно | Исключение с неопределённым исходом; get_run и backup_status после устранения причины, без догадки |
| Cleanup warning после подтверждения B2 | published + publication.cleanup_warning, сбор не блокируется ложным отсутствием backup |
| Небезопасная БД/sidecar/descriptor | Обычный managed opening отказывает; retry не открывает аварийный source ради backup |

Неполная неопубликованная попытка B2 не перезаписывается. Явный повтор сначала
доказывает по проверенному index, что копия всё ещё требуется, затем создаёт новый
уникальный backup_id. Успешно опубликованный snapshot распознаётся до этого шага.
Для этой обязанности B5 использует trigger=run и при явном retry; manual-retry
остаётся допустимым низкоуровневым B2 trigger. Orphan/частичные каталоги сохраняются; это может требовать дополнительного места,
автоматическая очистка orphan не добавлена. Подтверждённый retry снимает задолженность,
не создавая run. Отдельного разрешения «ещё один сбор с риском» нет.

```mermaid
flowchart TD
    A[Общий gate и проверенное открытие] --> B[Проверить initial и задолженность backup]
    B --> C[Нет unresolved running и копия подтверждена]
    C --> D[Создать запуск и сохранить наблюдения]
    D --> E[Зафиксировать успешное завершение]
    E --> F[Создать и проверить резервную копию]
    F --> G[Опубликовать index и подтвердить снимок]
    F --> H[Ошибка: succeeded сохраняется]
    H --> I[Следующий сбор заблокирован]
    I --> J[Явный повтор backup после устранения причины]
    J --> G
    G --> K[Следующий запуск разрешён при выполнении прочих условий]
```

## План повторного сбора по восстановленному снимку

Требуются RunScope, adapter, RequestedPeriod [L,T), явное timedelta Δ>0.
Неизвестный L выбирает вызывающая сторона/пользователь; None вместо периода — отказ.
Значения времени aware, нормализуются существующей моделью UTC.

Снимок runs читается согласованно в одной read-транзакции. Выбираются только
succeeded/complete с периодом и содержательным reason одной source/namespace/chat/adapter.
Поддерживаемая схема сейчас допускает только max/max_link; другие источники и
namespace отвергаются моделью, а не смешиваются. Browser/bot и регистр chat различаются.
Соприкасающиеся и пересекающиеся интервалы объединяются. Partial/unknown ничего
не добавляют и не вычитают. Вычисляются **все** gaps внутри [L,T), первый разрыв a;
при полном заявленном покрытии a=T. Предложение — один диапазон [a−Δ,T).

history_from — явная доступная нижняя граница истории, не позже L. При ограничении
начало обрезается до неё, overlap_truncated=True. При None доступность перекрытия
неизвестна; план сохраняет history_from=None и не обещает, что источник позволит его
прочитать. RecollectionPlan содержит scope/adapter/requested, объединённые
confirmed_intervals, gaps, first_gap, proposed, overlap, overlap_truncated, history_from.
Confirmed означает сохранённые заявления complete, не независимую проверку MAX.
Списки целиком в памяти, скрытого LIMIT нет; сортировка O(R log R), память O(R).

Для [L,T)=[1,10), Δ=1 и доступности до 0:

| Сохранённое complete | a | Предложение |
| --- | --- | --- |
| [1,5)+[5,8) | 8 | [7,10) |
| [1,4)+[6,8) | 4 | [3,10), включая повтор участка после внутреннего разрыва |
| [1,8), partial [3,5) | 8 | [7,10) |
| Нет complete | 1 | [0,10) |
| [1,10) полностью | 10 | [9,10), положительное перекрытие сохраняется |

План не выполняется автоматически. Повтор использует прежние устойчивые ID,
новые observation_key и действующие правила updated/no_change. Удалённые сообщения
и отсутствующие в чате прежние редакции могут быть потеряны безвозвратно.
Running после restore не прерываются: #7 должна безопасно разрешить их до нового run.

```mermaid
flowchart TD
    A[Явно активирован восстановленный snapshot] --> B[Прочитать его runs без изменения]
    B --> C[Объединить complete одной области и адаптера]
    C --> D[Найти все разрывы и первый непокрытый участок]
    D --> E[Добавить явное положительное перекрытие]
    E --> F[Вернуть план и ограничения доступности]
    F --> G[Будущий исполнитель после разрешения running по задаче 7]
```

## Матрица проверок и границы

Все данные искусственные, временные файловые БД и приватные тестовые профили.

| Критерий | Проверка |
| --- | --- |
| Initial и ротация | initial без run_id/полноты; три поколения; квитанция переживает retirement initial; после reopen нет нового initial |
| Любой succeeded требует backup | unknown/partial/complete; после finish snapshot содержит succeeded; failed/interrupted/running не ротируют |
| Ошибка и restart | Copy/ENOSPC до index → сохранённый succeeded, start запрещён, явный retry разрешает |
| Потеря ответа | Ошибка после index → проверка сохранённого снимка, published, повтор без ротации; неопределённый index → отказ до выяснения |
| Реальный process-kill | После COMMIT finish до backup и после замены index; сигнал достигнутой точки, busy конкурента, restart и проверка run/index/retry |
| Ресурсы | Ошибки primary/final close инъецированы на реальных соединениях; отозванный flow, gate удерживается, явный retry_close и успешный reopen |
| Restore | B3/B4 более ранней копии, план из её runs, новая initial нового поколения, SQL-ID не переопределяются |
| Покрытие | Соприкосновение/пересечение, внутренние разрывы, partial/unknown, другой chat/регистр/adapter, неподдерживаемые source/namespace, offsets, ограничение глубины |
| Отказы | Повреждённый index/baseline, публикация initial marker, sidecar исходника, конфликт finish, неверный timeout/Δ; сохранность предыдущих копий и запрет ложного успеха |

Process-kill — реальное завершение процесса в hook-точке, не power loss. ENOSPC,
закрытие/публикация/проверка/удаление и SQL ошибки проверяются инъекциями там, где
они указаны в тестах. Windows Server 2019/2022, cross-session, RDP/планировщик,
отключение питания, физические отказы диска и конкурентные замены путей не проверены.
Freeze остаётся POC, journal recovery/capture не реализованы. Регулярная эксплуатация
и готовность заказчику не заявляются. Итоговые результаты команд приведены ниже.


При self-review усилена сверка baseline с поколением публикации и trigger, чтобы
правильно оформленная ссылка на обычный run-backup не подтверждала initial.
Добавлены три регрессии (неверное поколение доступной/retired копии и non-initial).
Первый полный прогон остановлен до этого изменения; он не считается завершённым.
Начальный целевой прогон: 19 passed / 5 failed из-за ошибок новых тестов (неверное
поле MessageRecord.text и неуправляемые часы дочернего процесса), затем исправлены.
Промежуточные 29/31/33 passed не подменяют окончательные результаты после self-review.


## Результаты исходного head B5

- Окончательный целевой набор: **36 passed за 73.55 s**.
- Окончательный полный набор: **631 passed за 978.63 s**, включая B1–B4, CLI и B5.
- Pip check: **No broken requirements found**.
- Среда: CPython **3.14.10 AMD64**, SQLite **3.50.4**, Windows 10 x64
  **10.0.19045**, локальный NTFS. Windows Server 2019/2022 не проверены.
- 240 локальных Markdown ссылок/anchors и git diff --check проверены.

Команды из worktree D:\git\max-logistics-collector-b1:

    .\.venv\Scripts\python.exe -m pip install .
    .\.venv\Scripts\python.exe -m pytest tests/test_collection_workflow.py -q --basetemp .venv/b5-target-reviewed
    .\.venv\Scripts\python.exe -m pytest -q --basetemp .venv/b5-full-reviewed
    .\.venv\Scripts\python.exe -m pip check

Это новые проверки B5 на синтетических данных, не реальные проходы MAX и не прежние
595 тестов B4. E1 PR #22 на 5181addb59023fda4e68ca653d0df23e24ab2ca5,
тестовые данные/окружение и D:\max-collector-e1\attempt-01 не изменены.


## Отдельное ревью PR #27

Проверен исходный head 5abb3f06987271e74cf084314552b812a719f831.
Существенных дефектов runtime-кода по рассмотренным сценариям не обнаружено.
P3: уточнена граница проверки baseline. Для latest/previous доступны проверенные
manifest, и trigger/source_generation сверяются заново. Для retired initial
сохраняется приватная квитанция первоначальной проверки, сверяются формат, привязка
к descriptor, UUID и позиция/поколение в retired_ids. Повторная проверка удалённых
байтов или хеша уже отсутствующего manifest не обещается. Если retired backup
удержан pin и его файлы ещё существуют, B5 не заявляет отдельную ревалидацию
этого исторического manifest. Текущие latest/previous проверяются B2 независимо.
Квитанция не доказывает отсутствие посторонних изменений файлов.

Добавлены недублирующие сценарии: пересекающиеся complete [1,5)+[3,8);
интервалы, заканчивающиеся точно на L и начинающиеся точно на T, не закрывают
[from,to); retry старого succeeded не снимает задолженность более нового run,
не создаёт run/backup, сохраняет предыдущую копию и историю до/после reopen.
Только явный успешный retry backup нового run разрешает следующий start.

Подтверждены части критериев #19: initial; порядок COMMIT/backup при каждой coverage;
разделение результатов; restart/block/retry и потеря ответа; union/gaps/overlap по
восстановленному snapshot; синтетический повтор без дублей; ресурсы, gate и минимальные
фиксированные сообщения. Полное выполнение зависимости #7, регулярный исполнитель,
B6 и оставшаяся приёмка #3 остаются открытыми. Низкоуровневый Store/managed_open
может использоваться без B5: это библиотечный API, а не обход, предоставляемый
координатором регулярного сбора; смешивание прямых записей с B5 не даёт его гарантий.

Исходные результаты 36/631 выше получены ранее. Новые результаты после дополнений
ревью приведены отдельно ниже. Runtime-код и формат файлов не менялись.


Новые результаты отдельного ревью: **39 целевых passed за 80.81 s**,
**634 полного набора passed за 672.79 s**, pip check: No broken requirements found.
Проверена 241 локальная ссылка/anchor и git diff --check. Среда: CPython 3.14.10
AMD64 / SQLite 3.50.4 / Windows 10 x64 10.0.19045 / NTFS. Установленный runtime
побайтно совпадает с проверенным исходником; пакеты окружения не переустанавливались.

    .\.venv\Scripts\python.exe -m pytest tests/test_collection_workflow.py -q --basetemp .venv/b5-independent-target
    .\.venv\Scripts\python.exe -m pytest -q --basetemp .venv/b5-independent-full
    .\.venv\Scripts\python.exe -m pip check

Два исходных реальных process-kill сценария заново прошли в целевом и полном
наборах: сигнал даётся после возврата настоящего Store.finish_run (после COMMIT)
или после возврата настоящего _replace_index (замена index выполнена); до kill
конкурент подтверждает удерживаемый gate, после restart проверяются succeeded,
задолженность, index и отсутствие повторной ротации. Инъекции copy/publication/close
и cleanup не являются естественными отказами ОС. Power loss/диск, Windows Server,
cross-session и конкурентные замены путей остаются непроверенными. Прямое логирование
cleanup-групп недопустимо; пользовательская диагностика B6 остаётся отдельной задачей.
Блокирующих замечаний к синтетическому объёму B5 не осталось, регулярная эксплуатация
и полное выполнение зависимости #7 этим ревью не подтверждаются.

## Источник обоснования coverage

[Проект проверки периода #41](period-coverage-contract.md) не меняет B5:
union строится из succeeded/complete одной области и адаптера с reason/периодом.
Partial/unknown не добавляют и не вычитают покрытие; истину reason B5 не проверяет.
Реализация источника доказательств и её приёмка остаются отдельным этапом.
