# B3: выбор backup и подготовка рабочего кандидата

> Актуальное дополнение PR #45: поддерживаются исходная схема v1 и явное
> расширение v2 с происхождением автора `reply_panel`. Автоматической миграции
> при открытии нет. Публичный `enable_reply_authors(backup_path)` сначала выполняет
> штатный проверенный backup и публичное чтение копии под тем же владельцем
> ресурсов; затем транзакционно расширяет CHECK без изменения старых строк.
> Backup manifest, READY и B5-активация сохраняют фактическую версию 1/2.
> Исторические описания проверок v1 ниже не означают запрета этой явной операции.
> Полный актуальный контракт: [Reply-обогащение](reply-author-enrichment.md).

Реализация по [Issue #17](https://github.com/andreigkuznetsov/max-logistics-collector/issues/17)
на основе B1/B2/P2. B3 создаёт **новый файл кандидата**, а не активирует его.
Descriptor format=1 и SQLite v1 не меняются; CLI, MAX и состояния runs не изменяются.

## API и явное согласие

```python
from uuid import uuid4
from max_logistics_collector.restore_candidate import restore_preparation

with restore_preparation(storage_id) as preparation:
    selection = preparation.inspect_backup(backup_id)
    # Пользователь видит дату/coverage, выбирает именно эту копию и подтверждает
    # потерю данных после снимка. Без подтверждения prepare_backup отказывает.
    candidate = preparation.prepare_backup(
        selection, str(uuid4()), confirm_data_loss=True, timeout=30.0,
    )
# candidate ещё НЕ active; работа сборщика с ним здесь не разрешается.
```

`restore_preparation(storage_id, *, profile_dir=None, timeout=5.0)` — отдельный
maintenance-контекст. Общий gate захватывается **до чтения descriptor** и держится
до подтверждённого закрытия всех SQLite-соединений. Активная БД и её журналы не
открываются через SQLite и не проверяются на исправность: source может быть
аварийным. Из source читается только его reference из descriptor, не сам файл.
Один поток владельца, общий профиль/SID, закрытые сторонние клиенты — прежние
предпосылки. Default-профиль остаётся в LocalAppData; profile_dir — test/embedding seam.

- `inspect_backup(backup_id, *, timeout=30.0) -> BackupSelection`: принимает только
  явно заданный UUID **latest или previous**. Проверяет структуру B2 index, ссылку и исторические связи выбранной записи,
  manifest и выбранную копию: hashes/schema/integrity/FK/историю/представления/values.
  Не выбирает другую копию при отказе. Возвращает detached-модель: backup_id,
  manifest_sha256, index_generation, created_at, coverage_evidence, expected_descriptor.
  Последние два поля приватные и исключены из repr; это данные UI выбора, не логов.
- `prepare_backup(selection, attempt_id, *, confirm_data_loss=False, timeout=30.0)`
  требует буквальное True после подтверждения пользователя. Модель выборки
  повторно сверяется с descriptor и реальными метаданными, включая JSON-типы.
  Возвращает frozen ReadyCandidate: attempt_id/storage_id/backup_id/path/report_sha256;
  path исключён из repr, соединения/курсоры не возвращаются.
- `release_preparation(selection, attempt_id, *, timeout=30.0)` — явный отказ от
  подготовки/завершение её использования: сначала долговечно пометить RELEASED,
  затем освободить **только свой** pin. Данные кандидата/backup не удаляются.

Время backup не доказывает покрытие. coverage_evidence берётся из выбранного
снимка B2, сохраняет области и adapter, complete/partial/unknown без вычитания
complete. Автоматического вычисления периода повторного сбора в B3 нет.

## Каталоги, закрепление и состояния

Приватные каталоги создаются существующим механизмом B2 (current SID + SYSTEM)
до записи чувствительных метаданных. Существующие broad ACL/reparse paths отвергаются.

```text
backups/<storage_id>/<backup_id>/restore.pin
restore-candidates/<storage_id>/<attempt_id>/
  request.json
  candidate.sqlite3
  .ready-<uuid>.tmp       # никогда не READY
  ready.json
  released.json          # при явном освобождении; отменяет READY
```

`request.json` и `restore.pin` имеют format=1, attempt_id, confirm_data_loss=true,
selection целиком. Публикация pin — эксклюзивная запись, без перезаписи чужого pin.
На одну копию один владелец pin; новый конкурирующий attempt отказывает. B2 уже
сохраняет любую копию с restore.pin. Во время подготовки общий gate исключает
наши публикации, а после выхода persistent pin сохраняет копию до B4/явного release.

| Состояние | Признак / допустимое действие |
| --- | --- |
| INSPECTED | Модель выбора; диск кандидата не создан, публикация backup должна оставаться проверяемой |
| PREPARING | Уникальный приватный attempt, request, pin; файл может быть неполным, не READY |
| READY | Валидный атомарно опубликованный ready.json, matching request/pin/descriptor/candidate; не active |
| RELEASED | released.json делает прежний READY недействительным до удаления pin |
| Неоднозначное/повреждённое | Явный отказ, исходники/кандидат/pin сохраняются, не выбор по имени или mtime |

Ошибка или завершение процесса **не снимают pin автоматически**. Если pin
повреждён, B2 всё равно его сохраняет, а B3 не удаляет его догадками. Нужен явный
разбор. Если запрос читается и принадлежность подтверждена, release доступен
в новой maintenance-сессии. Повтор release идемпотентен; чужой новый pin не удаляется.
Release не запускает очистку ранее закреплённого retired backup.

## Подготовка и READY для B4

1. Под gate перечитать существующий descriptor, проверить expected storage_id,
   структуру B2 index, выбранную ссылку и опубликованный backup. Не открывать аварийный active.
2. Создать новый attempt UUID, request; эксклюзивно создать restore.pin.
3. Скопировать **проверенный standalone-backup**, не аварийный комплект, в новый
   candidate.sqlite3 через xb. Нет перезаписи существующей цели; flush+fsync.
   Это допустимое копирование неподвижной standalone-копии без журналов под gate,
   не неподтверждённый epoch/capture.
4. Проверить ACL/отсутствие sidecars, размер/побайтовый SHA256 равный backup;
   readonly-проверки schema/integrity/FK/истории/JSON/времени/data_digest дважды
   с подтверждённым закрытием и новым открытием. SQL-ID/sqlite_sequence, все
   версии, payload/effective_revision и runs сохраняются; running не прерывается.
5. Получить новый Windows FileReference кандидата и проверить отличие физической
   identity от backup и registered active. Повторить hash/reference после проверок.
6. Создать приватный READY-отчёт через unique temp + fsync + no-overwrite rename,
   перечитать и подтвердить. Сбой публикации может оставить неизвестный результат:
   повтор по тому же attempt_id обязан проверить ready.json.

READY report format=1: state=READY, request, candidate FileReference(path/volume_serial/file_id),
schema_version/file_size/sha256/data_sha256 и lineage(origin_storage_id, backup_id,
manifest_sha256). Request содержит **полный expected descriptor generation/active**,
согласие и исходную дату/coverage. Хеш отчёта возвращается вызывающему коду.
Логический storage_id сохраняется; FileReference новый. Это **не rebind**.

Требования к будущему B4: под тем же maintenance gate повторно проверить
полный expected descriptor, отсутствие RELEASED, matching pin/request/READY,
backup/candidate identity/hash и инварианты. Готовность B3 не является разрешением
на автоматическое переключение или продолжение сбора. B4 должен явно подтвердить
активацию, мигрировать управляющий descriptor в поддерживающий switch_pending формат
по [принятому протоколу](backup-restore.md#5-явное-восстановление-и-единственный-активный-путь).
Сам B3 descriptor не пишет, не выбирает активный путь и не меняет runs.
В обычном restore нельзя вызывать release_preparation перед активацией: он отменяет
READY. B4 должен сам освободить pin только после подтверждённой активации, с проверкой
собственной квитанции перехода/нового descriptor и исходного request. B3 release
привязан к прежнему descriptor и после изменения поколения намеренно не годится
как обход этого условия. При неизвестном исходе активации pin сохраняется.
Этот протокол финального освобождения относится к будущей реализации B4.

```mermaid
flowchart TD
    A[Maintenance gate] --> B[Существующий descriptor и индекс backup]
    B --> C[Явный выбор по ID, дата и покрытие]
    C --> D[Согласие на потерю данных]
    D --> E[Уникальный request и постоянное закрепление]
    E --> F[Новый рабочий файл из проверенного backup]
    F --> G[Проверки, закрытие и повторное открытие]
    G --> H[READY с происхождением, identity и expected descriptor]
    H --> I[Будущий B4: отдельная явная активация]
    F --> J[Ошибка: не READY, pin и файлы сохранены]
    J --> K[Явный release или новая попытка после разбора]
```

## Повтор, ошибки, ресурсы

Точный retry READY в новой сессии возвращает тот же результат только после всех
проверок. Допустима ротация index после подготовки: исходный UUID должен оставаться
в latest/previous либо retired_ids с **своим подтверждённым pin**. Изменение
регистрации, параметров, выборки, READY или candidate вызывает отказ.
Неполный attempt не продолжается и не перезаписывается: release, новый attempt UUID.
Чужой занятый каталог/файл/request/pin никогда не становится успешным кандидатом.

Readonly-соединения принадлежат PendingManagedClose из P2/B1. При неподтверждённом
close view отзывается, gate удерживается явным владельцем; в нём нет source Store,
но все extra connections остаются под защитой. Ограниченный retry_close выполняется
явно на потоке владельца. Ошибка тела не скрывается cleanup: сохраняются groups.
Не выводить группы/исходные исключения/coverage/path/payload в пользовательские
сообщения и логи; B6/#20 должен использовать безопасный allowlist. Успех операции
внутри контекста не заменяет успех его внешнего cleanup.

Кооперативный deadline не прерывает зависший системный IO. Закрытые сторонние
клиенты остаются предусловием; проверки ACL/reparse/reference не доказывают
защиту от всех конкурентных замен путей тем же SID. No-overwrite/atomic rename
и fsync не являются доказательством durability при отключении питания.

## Потеря регистрации и ограничения

В штатном режиме отсутствующий/повреждённый/неподдерживаемый descriptor — отказ
до открытия БД; UUID/поколение не угадываются. Для согласованного **нового логического
хранилища** есть отдельный restore_import_preparation(origin_storage_id,
confirm_new_storage=True, profile_dir=...). Он требует полного отсутствия store.json
и неоднозначных .store-*.tmp, явный origin_storage_id каталога и отдельное согласие.
Существующий/повреждённый descriptor не игнорируется этим режимом.

Import проверяет тот же опубликованный B2 catalog/manifest/снимок и создаёт новую
копию. BackupSelection.expected_descriptor=null, request.mode=import,
READY report.state=IMPORT_READY, ReadyCandidate.storage_id=null: **новый logical ID
ещё не назначен**. Origin хранится в lineage и request, не выдаётся за активный UUID.
Поколение утраченного descriptor неизвестно (None), не угадывается из manifest:
для import source_generation проверяется как положительное число происхождения,
без выдуманного верхнего предела. В штатном зарегистрированном B2/B3 прежняя
проверка source_generation <= descriptor.generation сохраняется. Общий B2-валидатор
получил именно этот явный unknown-context, не ослабление registered-проверок.

После проверки IMPORT_READY пользователь **отдельно** завершает pin-владение
через release_preparation и выходит из maintenance-контекста, затем явно вызывает
существующий P2 bootstrap_store(candidate.path, profile_dir=...). P2 заново проверяет
здоровый файл и создаёт **новый UUID/generation=1**, не восстанавливает старый. Между
этими вызовами нет автоматической активации: конкурентная регистрация заставит
bootstrap отказать, а не перезаписать её. B3 сам bootstrap не вызывает и descriptor
не пишет. Lineage остаётся в приватном отчёте рядом с кандидатом; в SQLite или
старую регистрацию оно не внедряется. Новый backup-workflow сможет учитывать его
отдельно; автоматическое распространение lineage в B5 здесь не реализовано.
IMPORT_READY нельзя передать B4 как обычный READY с expected active.

```python
from max_logistics_collector.restore_candidate import restore_import_preparation
from max_logistics_collector.managed import bootstrap_store

with restore_import_preparation(origin_storage_id, confirm_new_storage=True) as preparation:
    selection = preparation.inspect_backup(backup_id)
    candidate = preparation.prepare_backup(selection, attempt_id, confirm_data_loss=True)
    preparation.release_preparation(selection, attempt_id)
# Отдельное явное действие пользователя, только после подтверждённого cleanup:
registration = bootstrap_store(candidate.path)
# registration.storage_id новый; origin сохранён в отчёте кандидата.
```

Импорт не отменяет конфликт старого pin: чужое/неоднозначное закрепление не
перезаписывается и требует отдельного разбора. Release до bootstrap обязателен
для нормального завершения подготовки; неосвобождённый pin не удаляется автоматически.

B3 не реализует B4/активацию, автоматический повторный сбор, планировщик, MAX,
журнальное recovery или #7. Source/evidence и backup не очищаются. Не проверены
Windows Server/cross-session, power loss и физические отказы диска.

## Проверки

Только временные синтетические хранилища/профили. Проверены полная цепочка
updated→no_change→updated и reopen/sqlite_sequence/running; аварийные source/journal
неизменны; разные storage_id/unknown ID/consent/занятый путь; повреждение schema,
FK-clean gap revision и представлений; подмена candidate/READY/выборки; IO/validation/
publication/close failures; pin при ротации; explicit release/retry; реальный kill
дочернего процесса после частичного копирования, busy конкурента и повторное открытие.
ENOSPC/close/publication/validation failures — инъекции; process-kill не power loss.
Первоначальные результаты B3 до повторного review: **35 целевых passed (67.15 s)**, **550 полного набора
passed (473.62 s)**, pip check: No broken requirements found. Это main+B1+B2+B3,
не E1 из отдельного PR #22. Среда: CPython 3.14.10 AMD64 / SQLite 3.50.4 /
Windows 10 x64 10.0.19045 / фиксированный NTFS. Проверены 217 локальных Markdown
ссылок/anchors и git diff --check.

Команды из worktree D:\git\max-logistics-collector-b1:

    .\.venv\Scripts\python.exe -m pip install .
    .\.venv\Scripts\python.exe -m pytest tests/test_restore_candidate.py -q --basetemp .venv/b3-complete-target
    .\.venv\Scripts\python.exe -m pytest -q --basetemp .venv/b3-complete-full
    .\.venv\Scripts\python.exe -m pip check

При ревью исправлено избыточное требование здоровой невыбранной БД: обе регрессии
сначала воспроизвели отказ, затем прошли. Согласованность manifest/index проверяется
по всем ссылкам, данные БД — по явно выбранному backup. Во время разработки
промежуточные полные прогоны прерывались для этого исправления/дополнения import;
они не выдаются за завершённые проверки. Итоговый полный прогон выше завершён.
Уточнение process-kill доказательства: дочерний процесс реально завершается после
записи первых 4096 байт кандидата. Узкая тестовая замена _copy_file ставит его в
эту точку и посылает сигнал; это контролируемая пауза, не естественный отказ диска
или проверка прерывания зависшего IO. Проверяются сохранённые pin/request, отсутствие
READY, busy конкурента, освобождение gate ОС и явный release перед новой попыткой.

Прицельная проверка B3 не требует исправности невыбранного файла: пользователь
может явно выбрать healthy previous при повреждённой latest (и наоборот). Чужой
выбор не подставляется автоматически. Проверяются форма/поколение/ledger индекса,
ссылка выбранного UUID/hash и выводимые из его manifest исторические связи:
latest должен воспроизводить текущий index целиком, previous — предыдущее поколение
и согласованный retired ledger. Retired retry требует собственного pin и истории.
Наличие/исправность невыбранной копии B3 при этом не удостоверяет; это не делает её
пригодной. Reader публикации B2 по-прежнему проверяет обе копии. Структурно плохой
индекс или противоречие выбранной записи не обходятся даже ради восстановления.

Для согласованности индекса B3 проверяет manifest/validation и исторические связи
обеих его ссылок, но integrity/SQL/хеш **самой БД** требует только от выбранной
копии. Если невыбранный database.sqlite3 повреждён/недоступен, явно выбранная
здоровая копия допускается; если повреждены метаданные индекса/ссылок, B3 отказывает.
Это сохраняет строгую проверку связи latest.base_index с публикацией previous
из B2, не смешивая её с пригодностью невыбранной БД. Внутренний metadata_only
путь не выдаёт проверенный backup результат и не используется для B2-публикации;
публичные B2 операции неизменно выполняют полные проверки обеих копий.

Для повторного вызова вызывающий модуль сохраняет исходные selection и attempt_id
до prepare_backup; новое inspect после ротации может иметь другое поколение и не
заменяет исходный request. После потери памяти процесса исходная модель хранится
в приватном request.json: разработчик может восстановить BackupSelection из его
поля selection и передать её в prepare_backup/release_preparation в новой сессии.
Методы заново проверяют принадлежность, параметры, descriptor и pin; чтение request
само по себе не подтверждает READY. Поиск неизвестного attempt_id/автоматический UI
восстановления незавершённой подготовки здесь не реализованы. Не выводить request
в технические логи: он содержит приватные данные выбора и пути.

## Повторное ревью PR #25

Проверен исходный head 3ef7b3d84dc76c1e66fa82eb1c661eaf732ddcf0. Прежние 35/550
и pip check выше относятся к реализации до этого review.

### Найденные и исправленные P2

1. IMPORT_READY: булевы проверки lexists/glob не доказывали отсутствия регистрации
   при ошибке доступа или перечисления. Был возможен вход в import-контекст без
   подтверждённого отсутствия store.json/неоднозначных временных файлов.
2. READY/pin: такая же неопределённость released.json позволяла вернуть прежний
   READY после начавшегося release, если pin ещё оставался. Ошибка lookup pin
   могла дать ложный успех освобождения. Эти четыре случая воспроизведены на
   синтетических файлах узкими инъекциями до исправления.

Теперь _exists использует os.lstat: только FileNotFoundError означает отсутствие.
Остальные ошибки прерывают операцию безопасной фиксированной диагностикой.
Import перечисляет root.iterdir с явной обработкой ошибок, без подавляющего их glob;
неподтверждённая доступность не означает пустой профиль. Существующие/dangling
объекты не считаются отсутствующими. Изменения не создают новую регистрацию,
не меняют форматы, не снимают чужой pin и не активируют кандидата.

Основания для выбора API:
- [Python os.path.exists/lexists](https://docs.python.org/3.14/library/os.path.html#os.path.exists).
- [Path.exists: ошибки доступа и явный stat](https://docs.python.org/3.14/library/pathlib.html#pathlib.Path.exists).
- [Path.glob: подавление ошибок сканирования](https://docs.python.org/3.14/library/pathlib.html#pathlib.Path.glob).
- [Фактический Windows builtin CPython 3.14.10](https://github.com/python/cpython/blob/v3.14.10/Modules/posixmodule.c#L5101).

Инъекции различены: в Windows 3.14 lexists — native builtin, поэтому первоначальная
подмена Python os.lstat сама по себе его не затрагивала и не доказывала сценарий.
Регрессионные тесты инъецируют неоднозначный False на границе predicate и ошибку
строгого lookup; отдельный scandir fault реально проходит через Path.glob/iterdir.
Это **не реальные испытания Windows DACL отказа** или разных SID. После снятия
инъекции проверяется корректное завершение release, а прежний READY не оживает.

### Дополнительные доказательства

- Гонка создания: конкурентный файл появляется непосредственно перед xb;
  операция отказывает, чужие байты не меняются, READY отсутствует.
- Подтверждение другой selection с тем же attempt_id не принимается; pin/candidate
  не меняются. Rebind существующим P2 API меняет descriptor: старый request
  отвергается и не обновляет expected generation/active автоматически.
- Повтор release старой операции не удаляет pin новой операции; новый READY
  остаётся пригоден для своего точного retry.
- Реальный child.kill выполняется после записи 4096 байт через контролируемый
  copy-hook и сигнала готовности. До kill конкурент получает busy. После reopen
  сверяются pin=request, attempt/backup/mode, точные байты частичного кандидата,
  отсутствие READY, неизменность source/descriptor и исходных backup-метаданных.
  Selection восстанавливается из сохранённого request.json. Неполный retry
  отказывает; явный release и новый UUID дают готовый кандидат, старые 4096 байт
  не перезаписываются. Завершение процесса не считается power loss.

ENOSPC, lookup/scandir, публикация, close и partial-init faults — инъекции.
Реальные Windows ACL проверки прежнего B2 и process-kill не подменяют эти случаи.
B1/P2 owner по-прежнему удерживает gate до подтверждённого закрытия всех соединений;
сырые cleanup-группы не предназначены для пользовательских сообщений/логов.
Сценарии IMPORT_READY с новым UUID через отдельный P2 bootstrap проверяются в
целевом наборе; lineage остаётся во внешнем приватном отчёте, B3 descriptor не пишет.

Новые завершённые результаты review: **9 узких passed (22.04 s)**, затем
**43 целевых passed (108.44 s)** и **558 полного набора passed (625.77 s)**;
pip check: No broken requirements found. Старые 35/550 выше — до review, не новый
прогон. Среда: CPython 3.14.10 AMD64 / SQLite 3.50.4 / Windows 10 x64 10.0.19045,
фиксированный NTFS. Проверены локальные ссылки/anchors и git diff --check.

    .\.venv\Scripts\python.exe -m pytest tests/test_restore_candidate.py -q --basetemp .venv/b3-review-all
    .\.venv\Scripts\python.exe -m pytest -q --basetemp .venv/b3-review-full
    .\.venv\Scripts\python.exe -m pip check

После исправлений известных блокирующих замечаний в проверенном объёме B3 нет.
Сохраняются ограничения: closed external clients, кооперативный timeout,
нет доказательства защиты от всех конкурентных замен namespace. Реальный отказ
DACL в новых lookup-тестах не испытывался; Windows Server/cross-session/power loss/
физический диск не проверены. Нет B4/активации, повторного сбора или MAX.


B4 теперь реализован отдельно: [активация и освобождение pin](restore-activation.md).
Исторические ссылки на будущий B4 выше описывают границу B3: сам B3 не активирует.
B4 использует свой подтверждённый control receipt после active/cancel и не вызывает
B3 release с устаревшим descriptor; IMPORT_READY по-прежнему не обычный READY.
