# B4: явная активация кандидата восстановления

> Актуальное дополнение PR #45: поддерживаются исходная схема v1 и явное
> расширение v2 с происхождением автора `reply_panel`. Автоматической миграции
> при открытии нет. Публичный `enable_reply_authors(backup_path)` сначала выполняет
> штатный проверенный backup и публичное чтение копии под тем же владельцем
> ресурсов; затем транзакционно расширяет CHECK без изменения старых строк.
> Backup manifest, READY и B5-активация сохраняют фактическую версию 1/2.
> Исторические описания проверок v1 ниже не означают запрета этой явной операции.
> Полный актуальный контракт: [Reply-обогащение](reply-author-enrichment.md).

Реализован этап [Issue #18](https://github.com/andreigkuznetsov/max-logistics-collector/issues/18)
по R0–R5. [B3](restore-candidate.md) готовит файл; B4 меняет единственный active-path
в store.json. SQLite-схема v1 и informational CLI не меняются. Нет повторного сбора,
автоматического backup, планировщика, GUI или MAX. Runs не прерываются автоматически.

## API и подтверждение

```python
from uuid import uuid4
from max_logistics_collector.restore_activation import (
    activate_candidate, activation_status, complete_activation, cancel_activation,
)

operation_id = str(uuid4())  # сохранить ДО вызова
result = activate_candidate(
    storage_id, candidate.attempt_id, operation_id, candidate.report_sha256,
    confirm_restore=True, confirm_format_migration=True,
)
# Проверять result.state; наличие результата само по себе не означает active.
```

Все операции берут общий maintenance gate до чтения descriptor. Default-профиль —
LocalAppData, profile_dir — прежний test/embedding seam. Gate ждёт не более 5 s
(меньший timeout уменьшает ожидание). Start/complete/cancel имеют кооперативный
бюджет timeout=30 s по умолчанию; это не hard timeout для зависшего системного IO.
Статус по умолчанию ждёт gate до 5 s, timeout=0 допускает немедленный busy.
Сторонние SQLite/файловые клиенты должны быть закрыты; разные SID не поддерживаются.

- activate_candidate(storage_id, attempt_id, operation_id, ready_sha256,
  confirm_restore=False, confirm_format_migration=False, profile_dir=None, timeout=30).
  Требует отдельное явное подтверждение **этой** операции, не только согласие B3.
  READY SHA256, UUID attempt/operation и ожидаемый descriptor связаны в intent.
  IMPORT_READY не принимается. Default False не запускает миграцию/активацию.
- complete_activation(storage_id, operation_id, confirm_restore=False, ...):
  явное завершение совпадающего pending после новой полной проверки кандидата.
- cancel_activation(storage_id, operation_id, confirm_cancel=False, ...):
  явная отмена только pending, новое поколение с прежним A. Уже активированную
  операцию отменять нельзя. Отмена **не доказывает исправность A**: managed_open
  по-прежнему отвергает аварийный source/journal.
- activation_status(storage_id, operation_id, profile_dir=None, timeout=5):
  читает descriptor и связанный intent; не открывает SQLite, не делает cleanup.

Результат — frozen ActivationResult(operation_id, storage_id, state, generation,
cleanup_warning), без соединений, путей или переписки. State: not_started, pending,
active, cancelled, not_current. Not_current означает более позднее/другое управление;
старый intent не переигрывается. Unknown/corrupt intent — явный отказ, не догадка.
Active подтверждает состоявшуюся активацию данной операции, а не вечную исправность
содержимого рабочей БД; обычное открытие отдельно проверяет её здоровье.

## Descriptor format 2 и миграция

Format 1 bootstrap остаётся поддержан, но **не мигрирует при открытии**.
Существующий строгий v1 decoder сохранён: старый клиент отвергает format 2 до
preflight/SQLite. Новый reader поддерживает active форматов 1/2; pending блокируется.
V2 наследует поля v1, добавляя activation; switch теперь имеет строгую схему:

```json
{
  "format": 2,
  "storage_id": "<same canonical UUID>",
  "generation": 2,
  "phase": "switch_pending",
  "profile": "sqlite-v1-single-main-delete",
  "active": {"path":"<A>","volume_serial":"<8 hex>","file_id":"<16 hex>"},
  "switch": {
    "operation_id":"<UUID>","attempt_id":"<UUID>","backup_id":"<UUID>",
    "ready_sha256":"<64 hex>","request_sha256":"<64 hex>",
    "expected_sha256":"<64 hex>","expected_generation":1,
    "previous":{"path":"<A>","volume_serial":"<8 hex>","file_id":"<16 hex>"},
    "candidate":{"path":"<B>","volume_serial":"<8 hex>","file_id":"<16 hex>"}
  },
  "activation": null
}
```

Все ключи/типы/версии/UUID/хеши/ссылки проверяются строго, включая bool вместо int,
дубли JSON-ключей, canonical local paths без ADS/.., разные physical identities.
Неизвестный/противоречивый формат не открывает другую БД.

Успех: phase=active, active=B, switch=null, activation=копия switch +
{outcome:activated, completed_generation:g+2}. Отмена: active=A, outcome=cancelled.
Предыдущее activation допускается в pending только как предыдущая квитанция.
В active квитанция обязана соответствовать generation и выбранному active-reference.
После явного P2 rebind format 2 сохраняется, старая квитанция очищается: это более
позднее управление, не основание повторно активировать старую операцию.

Миграция v1→v2 выполняется **явно** только с confirm_format_migration=True:
проверенный v1 active(g) атомарно заменяется v2 switch_pending(g+1). Это здоровая
управляющая регистрация, не требование исправности аварийной SQLite A. Нет отдельного
промежуточного active/v2, который сделал бы ожидаемый descriptor B3 устаревшим.
Expected v1 из READY остаётся неизменным; его полный canonical SHA и поколение
записаны в transition. Новая physical identity не проходит через rebind.
После complete/cancel получается v2 active(g+2); автоматического downgrade нет.
Следующая B3/B4 операция работает с текущим v2 без повторной миграции.

## Протокол и границы сбоев

1. Под gate загрузить поддерживаемый descriptor и проверить storage_id.
2. Прочитать конкретный READY/request и их hash, отсутствие RELEASED, mode=registered,
   подтверждение, ожидаемый descriptor. Повторить B3: принадлежность backup/index,
   собственный persistent pin, схема/integrity/FK/history/значения, закрытие/reopen,
   новая FileReference и content hash кандидата. A и его журналы не открывать.
3. Сверить текущий descriptor **целиком** с expected, проверить отдельное согласие
   B4/миграции. Создать уникальный приватный каталог intent по operation UUID.
4. Атомарно опубликовать pending(g+1) через существующий unique temp+fsync+replace
   с CAS previous descriptor. Перечитать и подтвердить. Все обычные API блокируются.
5. Независимо повторить полную проверку READY/pin/кандидата, подтвердить pending
   целиком и отсутствие живых SQLite-соединений проверки. Атомарно active(g+2),
   перечитать/подтвердить. Логический storage_id и SQL-ID сохраняются.
6. Только после этого инвалидировать старый READY через B3 released.json, снять
   **свой** pin и записать cleanup receipt. Ошибка — active+cleanup_warning,
   не сообщение «активации нет». Закрыть ресурсы, затем освободить gate.

Приватный каталог: profile/activation-operations/<storage_id>/<operation_id>/.
intent.json format=1 содержит storage_id и transition. Он создаётся эксклюзивно,
не перезаписывается при retry; параметры попытки/READY/hash не меняются молча.
cleanup.json содержит format=1/transition_sha256/outcome, подтверждает завершённый
cleanup. Это не второй active-path и не основание открывать БД вместо store.json.
Предыдущие A, журналы, backup и файлы кандидатов не удаляются.

```mermaid
flowchart TD
    A[Общая блокировка обслуживания] --> B[Явные UUID операции и READY-хеш]
    B --> C[Полная проверка кандидата и expected descriptor]
    C --> D[Сохранённое намерение без перезаписи]
    D --> E[Атомарный pending: поколение g плюс 1]
    E --> F[Обычный доступ запрещён]
    F --> G[Повторная проверка и подтверждённое закрытие SQLite]
    G --> H[Атомарный active B: поколение g плюс 2]
    H --> I[Свой pin и cleanup receipt]
    I --> J[Освобождение gate, следующий managed_open открывает B]
    F --> K[Явная отмена pending]
    K --> L[Active A новым поколением, исправность A не обещана]
```

| Граница | Состояние после restart / действие |
| --- | --- |
| До intent или неполный intent | Descriptor прежний. Неполный operation dir не перезаписывается; отказ/разбор. Новый UUID допустим только с новым явным вызовом и тем же доказанным expected |
| Intent записан, до pending | not_started, единственный active=A. Повтор start проверяет всё заново, без обновления expected |
| Pending опубликован / ответ потерян | pending; managed_open/B2/B3 не открывают SQLite. Повтор start только сообщает pending. Явные complete/cancel проверяют operation/receipt |
| Проверка B после pending не прошла | Pending сохраняется, source не трогать; исправление причины либо явная отмена |
| Active опубликован / ответ потерян | Descriptor содержит квитанцию. Status/повтор возвращает active без второго переключения; обычный доступ только B после P2 health/identity checks |
| Ошибка снятия pin/cleanup | Уже active, warning; безопасный повтор cleanup под gate. Чужой pin не удалять |
| Cancel опубликован / ответ потерян | cancelled, active=A нового поколения. Повтор cancel идемпотентен, start не активирует заново |
| Позднейшая активация/rebind | Старый operation не переигрывается: not_current/отказ, никакого возврата по mtime/имени |

До pending отмена выполняется существующим B3 release: B4 cancel требует pending.
Если после публикации нельзя подтвердить исход из-за ошибки чтения, исключение
означает **неизвестный исход**, а не откат. Сначала activation_status по сохранённому
operation UUID. Нет автоматической догадки или подмены пустой БД.

После active рабочая БД закономерно меняется через Store. Retry не требует старого
snapshot hash для уже состоявшейся операции — иначе потеря ответа после новых
сообщений ошибочно выглядела бы как неудачная активация. Квитанция проверяет control/
operation binding; managed_open независимо проверяет текущее содержимое/identity.
После подтверждённого cleanup его receipt исключает повторное снятие чужого нового
pin, даже если исходный backup уже ушёл из ротации. При повреждении receipt — warning.

## Ресурсы и ограничения

Каждое SQLite-соединение B3 verification принадлежит P2 PendingManagedClose. Если
close не подтверждён, view отзывается, gate удерживается в сильном pending owner;
bounded retry_close выполняется явно на потоке владельца. Ошибка тела/cleanup
сохраняется group, не маскируется. Перед active все соединения уже подтверждённо
закрыты. Post-commit cleanup выполняет только операции приватных метаданных,
не открывает A или SQLite B и не меняет runs. Сырые группы/исключения нельзя
напрямую выводить в пользовательские сообщения/логи; #20/B6 остаётся отдельным этапом.

Gate защищает от сотрудничающих процессов приложения, не доказывает отсутствие
стороннего writer. ACL/reparse/identity/hash checks не являются защитой от всех
конкурентных замен namespace владельцем SID/администратором. Прежние предпосылки
локального фиксированного NTFS, одного профиля/SID и закрытых сторонних клиентов
сохраняются. Raw open_store не получает gate автоматически. При pending обычный
managed_open блокируется до preflight; явная cancel не обходит health проверки A.

Атомарный replace/fsync и process-kill не доказывают durability при power loss или
физическом отказе диска. Windows Server/cross-session/RDP/планировщик не проверены.
SQLITE recovery журналов, B5 автоматический backup/повторный сбор и #7 не входят.

## Проверки

Синтетические временные БД/профили. Успех/v1→v2/следующая v2 активация; restart/retry
после новых записей; stale expected/candidate bytes/identity/READY/pin; malformed v2;
отмена с аварийным A; legacy v1 parser до database preflight; intent/descriptor
faults; cleanup pin failure; unconfirmed close удерживает gate; process-kill после
intent/pending/active/cancel с явным сигналом и busy конкурента.
ENOSPC/публикация/close/cleanup — инъекции. Child.kill — реальное завершение процесса
в заданной hook-точке, не отключение питания.

Результаты исходного head B4 до целевого ревью: **34 целевых passed (77.79 s)**, **592 полного набора
passed (606.06 s)**, pip check: No broken requirements found. Среда: CPython 3.14.10
AMD64 / SQLite 3.50.4 / Windows 10 x64 10.0.19045 / NTFS. Полный набор включает
B1/B2/B3/P2/CLI, не E1 из отдельного PR #22. Проверены 230 локальных Markdown
ссылок/anchors и git diff --check; данные/окружения E1 сохранены.

Команды из worktree D:\git\max-logistics-collector-b1:

    .\.venv\Scripts\python.exe -m pip install .
    .\.venv\Scripts\python.exe -m pytest tests/test_restore_activation.py -q --basetemp .venv/b4-final-target
    .\.venv\Scripts\python.exe -m pytest -q --basetemp .venv/b4-final-full
    .\.venv\Scripts\python.exe -m pip check

Промежуточный полный прогон прерван для исправления сравнения JSON-типов cleanup
receipt; он не считается завершённым. В первом целевом прогоне поправлено ожидание
теста: journal source отвергается RegistrationError до SQLite, что является
корректным поведением. Итоговый полный прогон выше завершён после всех изменений.

При self-review исправлено сравнение типов cleanup-квитанции: status и retry
используют одинаковую строгую проверку JSON, true не заменяет format=1. Регрессия
сначала воспроизвела ложное отсутствие warning, затем включена в итоговый набор.


## Целевое ревью B4

Исходный проверенный head: ecea810592cc37145aa1df7623b8d8a4bb5fdf9d.
Исправлен P2: прямой вызов внутренних проверок B3 из B4 обходил обработчик
sqlite3.Error. Ошибка SQLite могла выйти с исходным SQL-диагностическим текстом.
Теперь start/complete переводят обычные ошибки SQLite в фиксированную
ActivationError без вывода исходного текста. Ошибки cleanup по-прежнему сохраняются
для программной обработки; сырые группы нельзя логировать. Отказ не меняет
ранее опубликованный descriptor и не удерживает gate после подтверждённого close.
Регрессии сначала воспроизвели дефект до pending и при explicit complete.
Это инъекция запроса к несуществующей синтетической таблице на реальном
verification-соединении, не имитация физического отказа диска.

Расширены проверки реального child.kill после записи intent, подтверждения pending,
active и cancel: до продолжения сверяются байты кандидата/READY/request и всего
выбранного backup/pin, intent, phase/generation и отсутствие изменений от status.
После retry/complete проверяются released/cleanup, снятие pin и полное равенство
текущего сообщения, всех версий, наблюдений и runs через публичный API.
Отдельная регрессия выполняет B1 backup_to, B2 публикацию и B3 подготовку с
format 2, включая новые записи уже в активированном рабочем файле.

Прежние 34/592 выше получены до этих исправлений; результаты повторной проверки
указываются отдельно. Границы power loss, сторонних клиентов и конкурентных
замен путей не расширены. B5, #7 и MAX не реализуются этим исправлением.


Новые результаты ревью: полный набор **595 passed за 808.28 s**, включая все
37 тестов B4. Целевой прогон дал 36 passed и один отказ нового теста из-за
неверного ожидания latest_id у dict-результата backup_catalog; после исправления
ожидания отдельный повтор дал 1 passed (36 deselected) за 8.78 s.
Это ошибка нового теста, не дефект API. Две диагностические регрессии до исправления
production-кода дали 2 failed, затем прошли в целевом и полном наборах.
Pip check: No broken requirements found. Проверена 231 локальная ссылка/anchor
и git diff --check. Среда прежняя: CPython 3.14.10 / SQLite 3.50.4 /
Windows 10 x64 10.0.19045 / AMD64 / NTFS.

    .\.venv\Scripts\python.exe -m pytest tests/test_restore_activation.py -q --basetemp .venv/b4-review-target
    .\.venv\Scripts\python.exe -m pytest tests/test_restore_activation.py -q -k v2_b1_b2_b3 --basetemp .venv/b4-review-compat
    .\.venv\Scripts\python.exe -m pytest -q --basetemp .venv/b4-review-full
    .\.venv\Scripts\python.exe -m pip check
