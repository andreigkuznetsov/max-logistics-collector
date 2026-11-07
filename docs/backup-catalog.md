# B2: каталог двух проверенных резервных копий

> Актуальное дополнение PR #45: поддерживаются исходная схема v1 и явное
> расширение v2 с происхождением автора `reply_panel`. Автоматической миграции
> при открытии нет. Публичный `enable_reply_authors(backup_path)` сначала выполняет
> штатный проверенный backup и публичное чтение копии под тем же владельцем
> ресурсов; затем транзакционно расширяет CHECK без изменения старых строк.
> Backup manifest, READY и B5-активация сохраняют фактическую версию 1/2.
> Исторические описания проверок v1 ниже не означают запрета этой явной операции.
> Полный актуальный контракт: [Reply-обогащение](reply-author-enrichment.md).

Реализовано по [Issue #16](https://github.com/andreigkuznetsov/max-logistics-collector/issues/16).
B1 отвечает за SQLite-копию и её проверки; B2 — за приватные метаданные,
публикацию и latest/previous. Схема SQLite v1, CLI и низкоуровневый Store не изменены.
Это не B3/B4 restore/активация, не B5 автоматический backup/блокировка сбора.

## API и владение

```python
from uuid import uuid4
from max_logistics_collector.managed import managed_open

attempt_id = str(uuid4())  # вызывающий код сохраняет до вызова
with managed_open(storage_id) as store:
    result = store.publish_backup(attempt_id, trigger='initial', timeout=30.0)
    index = store.backup_catalog(timeout=30.0)
```

Обе операции доступны только в живом managed-контексте на потоке владельца,
при уже удерживаемом общем gate и idle/committed соединении. Повторного gate нет.
`publish_backup(backup_id, *, trigger='initial', run_id=None, timeout=30.0)` возвращает
замороженный `BackupPublication(backup_id, generation, latest, previous, cleanup_warning)`.
`backup_catalog(*, timeout=30.0)` возвращает отсоединённый словарь проверенного индекса;
его изменение не меняет файлы. Отсутствующий индекс при чтении — отказ.

`initial`: run_id/status=null, coverage=unknown, reason=null; нет фиктивного запуска
или утверждения полноты. Initial может сохранять здоровое хранилище с прежними runs:
они остаются точными свидетельствами в coverage_evidence, но initial не является сбором.
`run` и `manual-retry` требуют существующий succeeded run из снимка; failed,
interrupted/running отвергаются. Время создания копии не является границей покрытия.
Области source/namespace/chat/adapter, run_id, [from,to), status/coverage/reason
сохраняются по всем runs из **самой копии**, без агрегации максимальной даты.
Complete/partial/unknown не смешиваются; повторный период вычислит будущий workflow
по [согласованному правилу](backup-restore.md#6-период-повторного-сбора), не B2.

Сохраняются предусловия P2/B1: фиксированный локальный NTFS, один managed-профиль/SID,
закрытые сторонние клиенты и отсутствие стороннего изменения staging/метаданных.
Default — LocalAppData; `profile_dir` остаётся явным тестовым/embedding seam.
Разные профили не разделяют gate. Приватные снимки B2 открываются только mode=ro
через уже существующего владельца дополнительных соединений B1. При неподтверждённом
close Store отзывается, gate/pin сохраняются в pending_managed_closes; явный
retry_close ограничен. Ошибки тела и cleanup сохраняются, не скрывают друг друга.

## Приватность и формат

Корень: `%LOCALAPPDATA%\max-logistics-collector\backups\<storage_id>\`.
CreateDirectoryW получает защитный дескриптор **при создании**, до содержимого:
защищённая DACL `D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;<current SID>)`.
Только текущий process SID и SYSTEM, full control с наследованием.
Новые backup/storage/attempt-каталоги создаются отдельно. На существующих каталогах
ACL не исправляется молча: проверяются разрешённые ACE/SID/маски; другой доступ,
NULL ACL, недостаточные права или reparse point означают отказ. Файлы наследуют
приватную DACL; ACL проверяется перед чтением метаданных/копии.
Администратор с привилегиями ОС не объявляется изолированным этой DACL.

```text
backups/<storage_id>/
  index.json
  .index-<uuid>.tmp                  # не активный индекс
  .attempt-<backup_id>/             # незавершённая/не опубликованная попытка
  <backup_id>/
    database.sqlite3
    manifest.json
    validation.json
    restore.pin                    # при закреплении; резерв для B3
```

Все имена UUID канонические; произвольные пути из метаданных не принимаются.
Неизменяемый final-каталог означает завершённую проверку файлов, но **не публикацию**:
публикацию доказывает только index. Неизвестные поля/версии, дубли JSON-ключей,
противоречивые поколения/ссылки и повреждение данных приводят к CatalogError без fallback.
Метаданные ограничены 16 MiB на файл: превышение — явный отказ, не усечение выборки.

Manifest format=1:

| Поля | Значение |
| --- | --- |
| backup_id, storage_id, source_generation | UUID попытки, логический ID и поколение descriptor, прочитанного под gate |
| created_at, verified_at | Служебное UTC с Z; не покрытие и не время сообщений |
| schema_version, application_version, sqlite_version | v1 и фактическая среда, версия приложения из importlib.metadata |
| trigger, trigger_run_id, status, coverage, coverage_reason | Initial без запуска; иначе succeeded run из копии |
| coverage_evidence | Все runs: run_id/source_system/identity_namespace/chat_id/adapter/status/requested_from/requested_to/coverage/coverage_reason, ID-порядок |
| file_size, sha256, validation_report_sha256 | Размер, SHA256 закрытой БД и точных байтов отчёта |
| base_index, index_generation | Индекс до публикации и ожидаемое новое поколение; запрет перебазирования старого кандидата |
| restore_lineage | null; восстановление B3/B4 ещё не реализовано |

Validation format=1: checks=[schema,integrity,foreign_keys,history,values,reopen],
data_sha256. Проверки реально повторяются при чтении индекса/кандидата; отчёт и
хеш не заменяют SQLite integrity/FK/историю. Хеши не доказывают достоверность MAX.
Manifest содержит чувствительные chat_id/reason; остаётся только в приватном каталоге.

Index version=1: storage_id, generation, latest, previous, retired_ids.
Ссылка = {backup_id, manifest_sha256}. Generation=0 означает только что созданный
пустой каталог (обе ссылки null); generation=1 — первая копия без previous;
после второй обе ссылки обязательны и различаются. latest соответствует поколению N,
previous — N-1. retired_ids хранит UUID ранее опубликованных выбывших попыток:
это минимальная защита от повторной ротации после удаления третьей копии, не список
кандидатов для восстановления. Размер ledger ограничен общим лимитом метаданных;
его будущая компактизация не реализована. Нет скрытого удаления записей ledger.

## Состояния и публикация

1. Под gate проверить существующий индекс **и обе текущие копии**. Для совершенно
   пустого нового каталога атомарно опубликовать пустой index generation=0.
   Пропавший index непустого каталога — отказ, не сброс поколений.
2. Создать уникальный приватный .attempt-UUID, вызвать B1 backup_to с остатком deadline.
   B1 закрывает и повторно проверяет database.sqlite3. Из этой копии взять coverage.
3. Записать validation/manifest эксклюзивно, flush+fsync. Повторить проверки
   manifest/hash/схемы/integrity/FK/истории/значений/coverage и подтвердить close.
4. Переименовать каталог в UUID без перезаписи. Сбой здесь оставляет неактивную попытку.
5. Записать уникальный соседний temp индекса с flush+fsync, атомарно os.replace
   index.json: latest=new, previous=old.latest, retired_ids += old.previous UUID.
6. Перечитать index, повторно проверить обе оставшиеся копии и соответствие предложению.
   Только затем вернуть успешную публикацию и разрешить очистку третьей.
7. Удалять только конкретную прежнюю third из старого index, только три известных
   файла и пустой каталог. Наличие restore.pin (даже непонятного содержимого),
   дополнительных файлов или ошибка не допускают опасной рекурсивной очистки.
   При ошибке очистки возвращается cleanup_warning, индекс уже опубликован.

Успешный результат внутри managed-контекста не предсказывает успех последующего
закрытия source. Внешний workflow обязан обработать ошибку выхода из managed_open.
Тайм-аут кооперативный B1/B2, не гарантирует прерывание зависшего системного IO.

```mermaid
flowchart TD
    A[Открытый managed Store и общий gate] --> B[Проверка индекса и прежней пары]
    B --> C[Новый приватный каталог попытки]
    C --> D[B1: копия, проверки, закрытие и reopen]
    D --> E[Manifest, покрытие из снимка и проверка кандидата]
    E --> F[Публикация каталога без перезаписи]
    F --> G[Атомарная замена индекса новым поколением]
    G --> H[Перечитывание и проверка latest и previous]
    H --> I[Очистка только незакреплённой третьей]
    I --> J[Результат B2]
    D --> K[Ошибка: прежняя пара сохраняется]
    E --> K
    F --> K
    G --> L[Ответ неизвестен: повтор по тому же UUID]
    L --> B
```

## Ошибки, повтор и границы сбоев

- До index замены действует старая пара; неудачная попытка сохраняется.
- Если index мог замениться, ошибка не означает отмену. Повтор с тем же UUID
  читает и проверяет index: latest/previous возвращает текущий результат без backup
  и ротации; конфликт trigger/run_id отклоняется. Для retired UUID — явный отказ
  «опубликован и выведен», без повторной ротации.
- Готовый неиндексированный кандидат можно допубликовать тем же UUID только если
  base_index равен текущему. После другой публикации — отказ, не автоматический rebase.
- Неполный каталог без пригодного manifest не продолжается: новая попытка — новый UUID.
  Сосуществование stage/final, повреждение index/manifest или потеря index требует
  разбора, а не выбора по имени/mtime. Исходные файлы и пригодные копии сохраняются.
- Ошибка удаления может оставить лишнюю/частично удалённую третью. Она уже не в
  latest/previous; обе пригодные копии проверены до удаления. Автоочистки orphan/temp,
  аварийных БД, evidence и чужих lineage нет. Retry опубликованной попытки не повторяет
  очистку. Закрепление restore.pin — только защитный контракт для будущего B3;
  сам restore/выбор/снятие pin не реализованы.
- Нехватка места не лечится удалением прежних latest/previous. Initial backup при
  ошибке не выдаётся за успешный сбор. Ошибка публикации не переписывает runs.
- Исключения имеют фиксированные сообщения. Нет логирования переписки, параметров SQL,
  manifest или пути пользователя. Группы cleanup/исходные ошибки предназначены для
  программной обработки, **не для прямого вывода в пользовательские логи/сообщения**.
  B6 должен строить диагностический отчёт по allowlist (#20).
- Atomic replace и fsync не объявляются гарантией при power loss. Испытания с kill
  проверяют только завершение процесса; физический диск/отключение питания не проверены.

## Проверки и основания

Первоначальные проверки B2 до повторного review: **30 целевых passed (73.68 s)**, **503 полного набора
passed (473.27 s)**, pip check: No broken requirements found. Это первоначальные прогоны
main+B1+B2; E1 из PR #22 в набор не включён. Среда: CPython 3.14.10 AMD64,
SQLite 3.50.4, Windows 10 x64 10.0.19045, фиксированный NTFS. Windows Server,
cross-session, запуск под другим SID, power loss/физический диск не проверены.

Независимая .NET Get-Acl инспекция нового синтетического каталога подтвердила
защищённую DACL и ровно current SID/SYSTEM FullControl. Проверены 205 локальных
Markdown-ссылок/anchors и git diff --check. При self-review исправлено смешение
bool/int в trigger_run_id на retry, закреплено отдельным регрессионным тестом.

Команды из worktree D:\git\max-logistics-collector-b1, ветка issue-16-backup-catalog:

    .\.venv\Scripts\python.exe -m pip install .
    .\.venv\Scripts\python.exe -m pytest tests/test_backup_catalog.py -q --basetemp .venv/b2-acceptance
    .\.venv\Scripts\python.exe -m pytest -q --basetemp .venv/b2-full
    .\.venv\Scripts\python.exe -m pip check

Окружение B1 переиспользовано без пересоздания. Ветка/окружение E1, авторизация
и D:\max-collector-e1\attempt-01 не изменялись; реальный MAX не запускался.
Сценарии tests/test_backup_catalog.py: initial/rotation/точное покрытие из снимка,
история updated→no_change→updated; до/после index replace; IO-инъекции; повреждённые
index/manifest/report/БД; orphan; потеря ответа/retired; pin; cleanup warning;
ACL; child process kill с сигналом достигнутой точки и реальным busy конкурентом.
В tests/test_backup.py остаются проверки самого B1; B2 не переносит тесты E1.

Официальные основания:
- [CreateDirectoryW: security descriptor при создании](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-createdirectoryw).
- [SDDL и DACL_PROTECTED](https://learn.microsoft.com/en-us/windows/win32/secauthz/security-descriptor-string-format).
- [os.replace](https://docs.python.org/3.14/library/os.html#os.replace): атомарная замена в пределах одной файловой системы; временный файл соседний.
- [Контракт B1](managed-backup.md): штатный SQLite backup, проверки и владение соединениями.

Для будущего B3 требуется отдельная maintenance-точка чтения каталога без открытия
аварийного source. Текущий публичный B2 API вызывается только из исправного managed
Store; его нельзя использовать как повод открыть аварийную БД. Внутренние проверки
копий отделены от source, но maintenance workflow здесь не реализован.

## Повторное review B2

Исходный проверенный head: 47a8fad1e8723c8cdbddfecbc4c4d27dc511d295.
Прежние 30/503 passed и pip check выше получены до этого review.

Подтверждены и исправлены:

- **P2, типы coverage_evidence:** сравнение Python допускало true/1.0 вместо
  целого run_id=1. Теперь сопоставляются канонические JSON-представления снимка
  и manifest: значения, структура и типы должны совпасть. Регрессии пересчитывают
  хеш manifest в index, чтобы проверять семантику, а не только checksum.
- **P2, историческая согласованность index:** latest.base_index мог противоречить
  индексу, который был опубликован previous. Теперь из каждого manifest и его
  ссылки восстанавливается ожидаемая публикация: latest сверяется с текущим
  index целиком, previous — с latest.base_index целиком. Ошибка retired_ids или
  исторической ссылки не принимается, даже при согласованных внешних хешах.
- **P3, доказательство process-kill:** прежняя точка copy стояла перед вызовом
  SQLite backup. Теперь процесс реально завершается после непоследнего
  backup_step (SQLITE_OK, remaining>0) на БД больше 64 страниц. Сигнал готовности
  отправляется из page callback; таймер не заменяет подтверждение достигнутой точки.

Новые сценарии проверяют следующие состояния после реального child.kill и нового
managed opening, с двумя заранее проверенными копиями A/B:

| Точка завершения | Доступный index | Остаток | Проверка повтора |
| --- | --- | --- | --- |
| Незавершённый SQLite backup_step | generation=2, latest=B/previous=A | .attempt-C/database.sqlite3 и возможные sidecars; manifest отсутствует | Тот же UUID отказывает; новый UUID публикуется. Неполная цель через SQLite не открывается |
| Готовый каталог, до замены index | generation=2, B/A | Полный C: database/manifest/validation; не опубликован | Тот же UUID публикует generation=3, без повторного backup |
| Сразу после замены index, до postcheck/cleanup | generation=3, C/B | Полный C; A остаётся лишней старой копией | Повтор C подтверждает index без новой ротации |

Во всех трёх случаях проверяются байты исходника и A/B, неизменность остатков
до повторной попытки, публичные версии/effective_revision в обеих индексированных
копиях после reopen. Конкурент действительно вызывает managed_open с тем же
профилем и получает busy, пока дочерний процесс владеет gate.

**Реальные операции Windows:** создание junction без админ-прав, отказ чтения
индексированной junction и отказ очистки перенаправленного retired-каталога;
назначение вне каталога копий остаётся неизменным. Подмена пути в cleanup-тесте
задана узким hook после публикации; это не доказательство защиты от всех возможных
гонок с посторонним файловым писателем. Для таких писателей сохраняется запрет
в предусловиях; reparse/ACL проверки не заменяют атомарный namespace guard.
Пути ../, обратный слеш, абсолютный путь и ADS в ссылке index отвергаются до
перехода за каталог. Символические ссылки/другие reparse tags отдельно не испытывались;
код отвергает общий FILE_ATTRIBUTE_REPARSE_POINT при стабильном пути.

**Инъекции:** IO/ENOSPC/permission, ответы до/после replace, close failure,
частичный отказ очистки после реального удаления первого файла. Последний
возвращает cleanup_warning, сохраняя опубликованный index и обе пригодные копии.
Ни эти инъекции, ни process-kill не являются испытаниями power loss/диска.
Дополнены проверки точных областей/адаптеров и пересекающихся complete/partial,
а также безопасного отказа на глубоко вложенном повреждённом index.

Новые результаты повторного review: **13 узких проверок исправлений passed
(34.69 s)**, затем **42 целевых passed (108.49 s)** и **515 полного набора passed
(474.90 s)**; pip check: No broken requirements found. Старые 30/503 не выдаются
за новые результаты. Сохранена среда CPython 3.14.10 / SQLite 3.50.4 / Windows 10
x64 10.0.19045 / NTFS. Проверены 207 локальных ссылок/anchors и git diff --check.

Команды новых итоговых прогонов:

    .\.venv\Scripts\python.exe -m pytest tests/test_backup_catalog.py -q --basetemp .venv/b2-review-all
    .\.venv\Scripts\python.exe -m pytest -q --basetemp .venv/b2-review-full
    .\.venv\Scripts\python.exe -m pip check

После исправлений известных блокирующих замечаний в проверенных границах B2 нет.
Схема, форматы, CLI, B1/P2 resource owner и runtime dependencies не менялись;
MAX/авторизация/E1 не запускались и не изменялись.


B3 теперь использует [отдельную maintenance-точку](restore-candidate.md) без открытия
аварийного source. Ранее описанный будущий B3 в этом документе относится к исходному
объёму B2; B2 публичный API по-прежнему требует исправный managed Store. При явном
импорте после утраты регистрации общий валидатор допускает неизвестный предел
поколения (None), а не выдумывает его; registered-контексты сохраняют прежний предел.
