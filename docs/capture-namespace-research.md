# P3: проверка предпосылки evidence-capture

**Статус: P3 начат исследованием, production-реализация не начата.**
Первые опыты ниже опровергли mandatory namespace guards и повторные presence checks.
Продолжение: [одноразовый epoch и согласованный срез C](capture-epoch-protocol.md)
выдержали проверенные расписания; готовая production publication не подтверждена.
Нет production capture API, manifest/CAPTURED и каталога попытки. Это не готовый
evidence-capture и не завершение P3/Issue #3. Исходная main после PR #13:
`69e21b808faa24c9f62a7b9a8d2e86b304b1b28b`.

Основания: [P1](session-gate.md), [P2](managed-opening.md),
[план и обязательный критерий P3](recovery-design.md#8-атомарные-pr-и-отсутствие-циклических-зависимостей).
Продуктовые решения ADR 006 не изменены. Тесты используют только временные
синтетические источники, зарегистрированные здоровыми через P2.

## Обязательный критерий и обнаруженный пробел

Конкурентное создание/изменение sidecar не должно приводить к публикации
несогласованного набора как успешного: согласованный набор либо явный отказ
без CAPTURED. Одной повторной проверки наличия файлов недостаточно. Проверка
обязательна **до реального использования** capture; она остаётся незавершённой.

Общий maintenance gate исключает участвующие managed-процессы. Он не блокирует
обычные файловые операции процесса, не использующего gate. Условие «сторонние
SQLite-клиенты закрыты» само по себе не является техническим резервированием
имени отсутствующего journal/WAL/SHM. Исследовательский actor намеренно выполняет
такие обычные операции на одноразовых файлах — не реальный MAX/сборщик.
Не усиливаем молча предусловие до «никакой процесс никогда не создаёт sidecars»
и не меняем ACL исходника, привилегии или политику Windows.

P1 защищает уже открытые файлы, но `FrozenFiles.absent` — последовательные чтения
namespace. Поддерживаемый набор будущего P3 — одна main без ATTACH и её существующий
rollback journal; WAL/SHM и неподтверждённый multi-DB/super-journal контекст должны
отвергаться. Поэтому ложное одновременное отсутствие WAL/SHM — реальный пробел
в допуске набора, даже когда main остаётся неизменным.

## Воспроизводимые опыты

`tests/test_capture_namespace_research.py` и subprocess-helper
`tests/helpers/capture_namespace_probe.py`. Исследовательские helpers находятся
только в tests, не в production-пакете. Это тесты **ограничений**, их успешное
прохождение не означает успешного безопасного capture.

| Опыт | Синхронизация и реальная операция | Фактический результат |
| --- | --- | --- |
| Directory handle + FILE_SHARE_READ, без write/delete sharing | Guard сообщает ready после получения handle каталога и freeze main; независимый actor затем создаёт journal и меняет его | Обе операции завершились при удерживаемом directory handle. Такой handle не резервирует отсутствующие дочерние имена |
| Directory R oplock | Реальный FSCTL_REQUEST_OPLOCK возвращает ERROR_IO_PENDING=997 (grant), event до ready не установлен; actor создаёт journal | Создание завершилось, event установлен, original=1/new=0, flags=0: ACK не требовался; это уведомление, не блокировка namespace |
| Directory RH oplock | Та же последовательность, level=3 | Создание завершилось, original=3/new=0, flags=1, ACK-флаг выставлен. Сам ACK-флаг в этом опыте не означал блокирования создания child; не обобщать его до запрета всех namespace-операций |
| Последовательное определение absent | Actor поддерживает WAL или SHM существующим всегда; переключается только после фактического отказа CreateFileW для WAL | Freeze возвращает absent и для WAL, и для SHM, хотя такого состояния одновременно не было |
| Одна и три повторные presence-проверки | После реального exists(WAL)=False actor создаёт WAL, затем удаляет SHM, до следующей проверки exists(SHM) | Проверки опять возвращают all-absent; отсутствие повторено, согласованность не доказана |

Для последнего контрпримера начальное состояние WAL=absent, SHM=present.
Actor всегда сначала создаёт второй файл, затем удаляет первый: ни в одном
переходе оба не отсутствуют. При чтении WAL actual CreateFileW/exists возвращает
отсутствие; barrier разрешает actor создать WAL и убрать SHM; чтение SHM возвращает
отсутствие. Обёртки теста только наблюдают **реальный** результат ОС и синхронизируют
переход, не подменяют его. Это не спор о «более старом» срезе: карта all-absent
не существовала ни в одной точке исследуемого интервала.

Main — настоящая synthetic v1 SQLite, созданная и закрытая до опытов. Gate и
freeze удерживаются; main проверяется побайтно. Capture не создаёт placeholder
sidecars: новые sidecars создаёт только явный synthetic competitor для сценария
гонки. После появления sidecars исходник не открывается SQLite, журнал не
применяется, статусы runs не меняются. Никакого успешного отчёта не публикуется.

Helpers используют JSON pipe ready/result, ограниченные wait/communicate,
finally kill/reap дочерних процессов. Нет таймера освобождения владельца. Readiness
oplock проверяется после настоящего grant; результат actor получен до остановки
guard. Native overlapped-буферы удерживаются до завершения/cancel completion.
Если bounded cancellation не подтверждается, только disposable helper завершается
с кодом 97, не освобождая буферы вручную и продолжая процесс. Parent считает это
ошибкой теста и гарантирует завершение. Это **не** готовый production cleanup
асинхронного guard; будущий код обязан сохранить явное владение по контракту P2.

## Что опровергнуто, а что нет

Доказаны конкретные контрпримеры для directory sharing и проверки absent,
а также неблокирующее завершение создания journal в опытах R/RH oplock.
Они согласуются с [официальным FSCTL_REQUEST_OPLOCK](https://learn.microsoft.com/en-us/windows/win32/api/winioctl/ni-winioctl-fsctl_request_oplock):
directory R/RH при изменении содержимого даёт advisory break. Типы структур:
[input](https://learn.microsoft.com/en-us/windows/win32/api/winioctl/ns-winioctl-request_oplock_input_buffer),
[output](https://learn.microsoft.com/en-us/windows/win32/api/winioctl/ns-winioctl-request_oplock_output_buffer).
Нельзя считать ACK-флаг универсальным запретом на child creation.

**Это не доказательство невозможности optimistic epoch-подхода.** Новое
[исследование E/C](capture-epoch-protocol.md) проверяет именно этот подход.
Уведомление может быть частью алгоритма, который отклоняет изменившийся интервал
или устанавливает согласованный срез в точке C. На первом head 94634b8 такого
алгоритма не было. Его описание, аргумент в принятой API-модели и результаты новых
опытов теперь находятся в связанном документе E/C; production publication при
process crash всё ещё не реализована и не подтверждена.
Нельзя автоматически приравнять «увидели уведомление» к «источник заблокирован».
Один последний poll события перед записью отчёта тоже не доказывает стабильность
до публикации. После такого poll actor может выполнить операцию до записи marker.
Если предлагается более ранний согласованный срез C, нужно явно доказать, что
**все** опубликованные presence/identity/bytes принадлежат одному C; простое
несовпадение с источником после C само по себе ещё не доказывает порчу среза.

Не исследованы все возможные Windows-механизмы; нет утверждения об общей
невозможности P3. Не доказаны final-poll/публикация без гонки, сбои публикации
capture, нехватка места/ACL и остановка процесса во время настоящего копирования.
Тесты не меняют ACL/привилегии и не запрашивают права записи в исходный каталог
ради блокировки. TokenElevation=False в реально проверенном процессе.

## Варианты продолжения и зависимости

| Вариант | Необходимое доказательство/изменение | Решение сейчас |
| --- | --- | --- |
| Optimistic epoch + immutable held files, явно определённый срез C | Единый C, события в каждом окне, затем production cleanup и публикация | Исследован в продолжении E/C; следующий узкий шаг после review — production guard с явным владением, не готовый capture |
| Обязательное участие всех изменяющих namespace процессов в gate | Надёжно контролировать всех акторов, включая обычное создание файлов; это сильнее действующего проверяемого критерия конкурентного actor | Не принимать молча; изменение границ эксплуатации требует отдельного согласования |
| Изменение source directory ACL/отдельный исполнитель с другими правами | Закрыть уже открытые handles, доказать отсутствие обхода владельцем, безопасно восстановить права после сбоя | Не разрешено текущим заданием; исходный ACL не менялся, это не рекомендуемый тихий workaround |
| Snapshot/VSS или отдельный привилегированный механизм | Права, совместимость, состав SQLite-набора, lifecycle snapshot и process-crash | Не реализовывать без отдельного проекта/согласования прав; лишняя сложность для минимального прототипа |

Advisory-only результат сам по себе не обосновывает новый отказ от критериев.
На первом head следующим шагом было исследование E/C; оно выполнено в этом draft.
Текущий следующий шаг описан в документе E/C: review аргумента и отдельный узкий
implementation guard, **не P4**, без замены критерия «согласованный набор либо отказ».
Если потребуется менять сам критерий
или права/условия, сначала отдельное согласование. Принятые ограничения не менялись.

## Отложенная реализация, формат и состояния

[План каталога и manifest](recovery-control.md#5-каталог-попытки-и-доступ) остаётся
проектом. Новых runtime форматов/состояний в этом PR не вводится.

- Будущий manifest: format/storage_id/generation/attempt_id/policy, source path и
  Windows identity, имена/размеры/SHA256, present/absent journal/WAL/SHM,
  registration snapshot и версии среды. Не только копия main при наличии journal.
- LocalAppData recovery/storage_id/attempt_id с private ACL до записи данных;
  evidence отдельно от work/candidate; нет автоматической очистки и overwrite.
- Частичная попытка без завершённого manifest/отчёта не равна CAPTURED.
  Успешный CAPTURED — только сохранённый набор, не RECOVERED/READY/активация.
- До подтверждения guard не реализуются copy/manifest/publication/ENOSPC/retry;
  их тесты остаются будущими, не отмечаются пройденными по этим пяти опытам.
- P2 cleanup для будущего guard: явный владелец всех pending I/O/buffers/handles
  и maintenance gate; неподтверждённое освобождение не считать успешным, ошибки
  тела и cleanup не терять. Тестовый helper с process exit не заменяет этот API.

```mermaid
flowchart TD
    A[P3 prerequisite: namespace guarantee] --> B[Directory sharing and oplock probes]
    B --> C[No mandatory child-name reservation confirmed]
    C --> D[Reproducible false all-absent map]
    D --> E[Stop dependent capture implementation]
    E --> F[Prove epoch and consistent cut C or agree another mechanism]
    F --> G[Only after proof: capture copy, private ACL, manifest, publication tests]
    G --> H[CAPTURED is not recovery or activation]
```

## Проверки и среда

Windows 10 x64 10.0.19045, CPython 3.14.10 AMD64, SQLite 3.50.4, NTFS.
Реальный TokenElevation=False; не делались EnablePrivilege или изменения source ACL.
Server 2019/2022, cross-session/RDP/планировщик и другие ФС не проверены.
Process kill/cancellation в helper не является отключением питания/отказом диска.

```powershell
& .\.venv\Scripts\python.exe -m pytest tests/test_capture_namespace_research.py -q -s --basetemp .venv/p3-namespace-target
& .\.venv\Scripts\python.exe -m pytest -q --basetemp .venv/p3-research-full
& .\.venv\Scripts\python.exe -m pip check
```

Целевые результаты: **5 passed** (2.20 s) — подтверждены ограничения, а не готовность
capture. Прежние 64/414 и pip check относились к P2, не к реализации P3.
Новый полный прогон после добавления исследовательских тестов: **419 passed**
(224.43 s), `pip check` — `No broken requirements found`. Проверены diff и 148
локальных ссылок/целевых якорей Markdown. Production src, схема, CLI, зависимости
и P2 cleanup не менялись. Review helpers подтвердил реальные Win32-вызовы,
последовательность barriers и ограниченную очистку процессов. Эти результаты
не закрывают будущую приёмку copy/ACL/manifest/publication/crash recovery.
