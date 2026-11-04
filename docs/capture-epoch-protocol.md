# P3: предлагаемый одноразовый epoch и срез C

Статус на этапе постановки опыта: **исследовательский протокол, не production API**.
Алгоритм и инвариант ниже записаны до реализации нового эксперимента.
Обязательный критерий не меняется: весь принятый набор должен соответствовать
одному согласованному состоянию, иначе явный отказ. Не обещается самый свежий
набор к моменту публикации. Recovery/активация/runs не входят в исследование.

## Модель и границы прежних выводов

См. [первые опыты](capture-namespace-research.md). Они опровергли обязательную
блокировку дочерних имён directory sharing/R/RH и достаточность повторного exists.
Они **не** опровергли проверку одноразового epoch и не доказали невозможность P3.
Сценарий с чередованием WAL/SHM выполнял произвольные файловые операции. Это не
нормальный rollback-цикл одного SQLite-клиента, не смена journal_mode через SQLite
и не модель поведения сборщика. Не расширять из него угрозы до злонамеренного
администратора, raw-disk, нового driver/VSS или произвольных повреждений.

Managed-клиент остановлен gate. Сторонний реальный SQLite writer не должен
работать при maintenance: захват его открытого RW main конфликтует с read freeze;
новый writer под freeze может открыть readonly, но INSERT не должен пройти.
Такие попытки — нарушение предусловия закрытых клиентов, проверяемое на отказ.
Не запускался сторонний SQLite reader на hot source: даже чтение может применить
journal ([SQLite locking](https://www.sqlite.org/lockingv3.html#dealing_with_hot_journals)).
Такой доступ остаётся запрещённым эксплуатационным условием, а не новой гарантией
epoch. Private verification-копия не является source.
Установка/изменение sidecar обычной файловой программой — отдельный namespace
fault-probe обязательного критерия, а не утверждение о реальном SQLite. В новых
опытах не создаются placeholder journals: материал journal заранее производит
SQLite на изолированной синтетической копии; его перенос конкурирующим actor
будет явно отмечен как обычная файловая операция, не SQLite-транзакция.

## Точное определение

**Epoch E** — время жизни ОДНОГО конкретного успешного pending-запроса directory
R oplock (`OPLOCK_LEVEL_CACHE_READ`) на каноническом локальном NTFS-каталоге.
Это не timestamp, не счётчик USN/ReadDirectoryChanges и не descriptor generation.
E имеет состояния pending/invalid; после первого break/completion/error становится
invalid навсегда. В пределах попытки нельзя reset event, ACK/rearm или начать новый
epoch поверх уже прочитанного списка. Автоматических повторов нет: одна попытка.

**C** — точка финального подтверждения pending того же E после получения всех
read-handles, проверки presence/identity и завершения чернового копирования.
Подтверждение в исследовании: GetOverlappedResult(FALSE) даёт ERROR_IO_INCOMPLETE;
неожиданный результат — отказ. Если E invalid до C, набора нет, успех не фиксируется.
После C черновик запечатан как срез E/C; новые source-reads/добавление новых sidecars
к нему запрещены. Установка отсутствовавшего файла после C не обязана попадать в
этот уже установленный срез; это не разрешение смешать старый main и новый journal.

## Алгоритм до опытов

1. Maintenance gate, active descriptor и ожидаемый storage_id. Зафиксировать
   source path/identity из P2; не открывать аварийный main через SQLite.
2. Получить E до чтения presence. Невозможность grant/unknown status — отказ.
3. Обнаружить main/journal/WAL/SHM. WAL/SHM дают отказ. Взять read-handles main и
   каждого существующего journal с FILE_SHARE_READ без write/delete, сверить identity.
   Любое несовпадение/ошибка/активный writer — отказ. Не создавать отсутствующие имена.
4. Через удерживаемые handles прочитать/скопировать целиком main и journal в
   одноразовый research draft вне исходного каталога. Это ещё не успешный результат.
   Сохранять точную карту presence вместе с теми же bytes/identity.
5. Проверить pending того же E: это предложенная точка C. Первый break, completion,
   cancel/ошибка или неизвестное состояние → отказ без успешного research verdict.
6. Успешный исследовательский verdict относится только к зафиксированному C.
   Удерживать handles до конца опыта. После C источник может получить новый sidecar,
   но черновик не обновляется. Нет production manifest/CAPTURED/READY.
7. Ограниченная отмена pending I/O и cleanup. Буферы не освобождать до подтверждения
   завершения. Исследовательский helper допускает принудительное завершение самого
   disposable процесса при невозможности cleanup; это не production-контракт P2.

**Условный инвариант:** если directory R epoch действительно invalidated при каждой
релевантной namespace-мутации до C, то все отсутствия верны одновременно в C.
Все присутствующие файлы с момента получения read-handles неизменны; скопированные
bytes/identity равны их значениям в C. Следовательно, весь набор относится к одному
C. Неизменность отдельных файлов без первой части инварианта недостаточна.

Принципиальный вопрос проверки — достаточно ли документированных break/completion
правил для такого ordering-вывода; факт работы на нескольких расписаниях сам по
себе его не доказывает. Это условный аргумент, не готовая гарантия произвольных ФС,
filters/mappings или скрытых операций вне принятой модели.

## Основания Windows API (отдельно от опыта)

| Утверждение | Официальное основание | Что должен отдельно проверить опыт |
| --- | --- | --- |
| Pending grant и одноразовое уведомление directory R | [FSCTL_REQUEST_OPLOCK](https://learn.microsoft.com/en-us/windows/win32/api/winioctl/ni-winioctl-fsctl_request_oplock) | Grant=997, до изменения pending, при namespace mutation completion |
| Break завершает IRP; R не задерживает операцию до ACK | [Breaking oplocks](https://learn.microsoft.com/en-us/windows-hardware/drivers/ifs/breaking-oplocks) | Actor завершает изменение; исследование не трактует уведомление как запрет |
| FALSE + ERROR_IO_INCOMPLETE означает ещё pending | [GetOverlappedResult](https://learn.microsoft.com/en-us/windows/win32/api/ioapiset/nf-ioapiset-getoverlappedresult) | До/после barriers получить реальные pending/completed статусы |
| Manual-reset event сохраняет signalled до reset | [CreateEventW](https://learn.microsoft.com/en-us/windows/win32/api/synchapi/nf-synchapi-createeventw), [WaitForSingleObject](https://learn.microsoft.com/en-us/windows/win32/api/synchapi/nf-synchapi-waitforsingleobject) | Event не сбрасывается, первый break не переиспользуется |
| Sharing-режим удерживаемого handle запрещает несовместимый доступ | [CreateFileW](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-createfilew) | Активный RW writer конфликтует, новый INSERT/прямая запись в удерживаемый файл не проходят |
| File reference из удерживаемого handle | [GetFileInformationByHandle](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-getfileinformationbyhandle) | Main соответствует регистрации, источники ID сопоставлены с независимым stat oracle |
| Синхронное чтение удерживаемого файла | [ReadFile](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-readfile) | Полные bytes main/J прочитаны без повторного открытия source по пути |
| Cancel не равен подтверждению завершения | [CancelIoEx](https://learn.microsoft.com/en-us/windows/win32/api/ioapiset/nf-ioapiset-cancelioex) | Ограниченный wait/completion, сохранённые buffers до него |

Здесь нет буфера очереди имён и его overflow, нет конечного числового счётчика,
который можно переполнить. Нужен один факт «E уже invalid», а не список изменений.
Ошибка/неожиданная completion не восстанавливает E. Потеря/close handle, cancel,
неподтверждённое состояние и потеря процесса означают отказ/незавершённость, не
допуск к успеху. Это не утверждение, что ОС/драйвер никогда не потеряют notification:
ordering и полнота break относительно принятой модели остаются предметом аргумента.

Порядок обработки выбран намеренно без RH: grant R → pending → файловая операция
может вызвать break и завершение IRP без ожидания нашего ACK → приложение узнаёт
invalid через тот же OVERLAPPED. ACK не посылается, E не «ремонтируется» в этой
попытке. Даже если сигнал пришёл между двумя poll, он не исчезнет; final completion
не станет опять ERROR_IO_INCOMPLETE. Для неизвестного статуса нет трактовки «чисто».

## План минимального эксперимента

Работать только с temporary synthetic v1 и journal от настоящей SQLite-транзакции
на disposable fixture. Аварийный source после этого не открывать SQLite.
Oracle содержит весь допустимый набор и логическое исходное содержимое, а не только
ожидаемые SHA отдельных файлов. Принятый research draft сравнивать целиком с oracle;
при отказе нельзя выдавать оставшиеся draft-файлы за успешный набор.

Barriers: before epoch; after discovery/before handles; midway copying; after C
before verdict. Отдельные actors: SQLite writer и ordinary-file sidecar installer.
Согласованный более ранний C допустим только если все поля/bytes действительно
относятся к нему; после-C изменения нельзя незаметно дочитывать в результат.
При появлении контрпримера остановиться, сохранить его, не перебирать новые механизмы.

## Результат исследования: 14 новых расписаний

`tests/test_capture_epoch_research.py` и отдельный helper
`tests/helpers/capture_epoch_probe.py`, без изменений production-кода и старого
namespace-helper. Во всех строках этап обозначает barrier, а не sleep/таймер.

| Конкурент / окно | Реальная операция | Наблюдаемый результат |
| --- | --- | --- |
| Без конкурента, healthy | Synthetic v1 main, journal отсутствует | Принят whole-set срез, логические строки совпали с oracle |
| Без конкурента, hot | Процесс SQLite выполнил большой UPDATE со spill и завершился до COMMIT | Принят main+настоящий journal; SQLite на отдельной копии восстановила весь oracle исходного COMMIT |
| File actor до E | Установка journal, ранее созданного SQLite на изолированной matching fixture | Journal вошёл в C, принят полный набор |
| File actor после discovery до handles | Та же установка | Отказ presence-changed, C не установлен |
| File actor во время copy | Та же установка | Отказ epoch-invalid, C не установлен |
| File actor после C перед verdict | Та же установка | Принят прежний C без нового journal, late epoch стал completed; смешивания с после-C состоянием нет |
| SQLite writer до E | Публичный observe с COMMIT и закрытием до начала E | Принято новое полное состояние с двумя версиями; не старый снимок |
| SQLite writer после discovery | Настоящие BEGIN IMMEDIATE/UPDATE, живой RW main и journal | Отказ acquire, WinError 32; actor позже откатил только свою транзакцию |
| SQLite writer во время copy | BEGIN/UPDATE под уже взятыми handles | UPDATE отклонён SQLITE_READONLY; C согласован и принят |
| SQLite writer после C | UPDATE | SQLITE_READONLY, прежний C принят |
| File actor, изменение настоящего J до handles | Полная перезапись другим genuine matching journal (не placeholder) | Отказ epoch-invalid, даже при том же присутствующем имени |
| File actor, изменение J во время copy | Попытка открыть существующий J на RW | WinError 32, C принят без изменений |
| File actor, изменение J после C | Та же попытка | WinError 32, C принят без изменений |
| File actor ABA после discovery | Установка genuine J и удаление до продолжения | Текущие presence/bytes снова прежние, но E invalid; отказ |

В verbose-прогоне 16.33 s: 9 принятых **исследовательских** срезов и 5 отказов.
Отказ не публикует verdict успеха; оставшийся research draft не считается набором.
Для каждого принятого результата oracle сравнивает одновременно точный список
файлов, карту presence, все bytes и значения source references (file ID проверяется
независимым Python stat, volume — принятой регистрацией), затем на **отдельной
копии** проверяет integrity/FK и все строки runs/messages/observations/versions/
sqlite_sequence. Это не только сверка SHA отдельных файлов. После проверки
source main/sidecars повторно сравниваются целиком; исследовательский reader их
не меняет. Изменения source в fault-пробах выполняет только явно описанный actor.
Native SQLite открывает дополнительную verification-копию draft; и source,
и исходный запечатанный draft после oracle-проверки остаются побайтно прежними.
Успех опыта требует одновременно accepted verdict, завершение helper с кодом 0
и прохождение whole-set oracle. Один IPC verdict до cleanup не является durable
completion marker; непроверенный cancel/exit не даёт успешного результата теста.

Journal-fixtures произведены реальным SQLite до начала опыта, без parser/правки
формата/резервирования отсутствующих имён. File actor переносит/перезаписывает
эти bytes обычными операциями: это проверка namespace-устойчивости, **не**
доказательство происхождения импортированного journal и не допуск такого
неподтверждённого набора к будущему recovery. Истинный hot-сценарий отдельно
создан SQLite непосредственно на ещё здоровом source; после аварии source SQL
не выполняется. Верификация SQLite-копии — только oracle опыта, не worker P4.

## Аргумент корректности в принятой модели

1. Directory R по официальной семантике breaks при изменении результатов
   перечисления каталога; это включает создание/удаление/переименование целевых
   имён. На break завершается первоначальный IRP. Нам нужен этот факт, а не
   ожидание ACK или запрет операции. Ссылки API в таблице выше.
2. Один и тот же запрос не перевыдаётся; completion/ошибка необратимо invalidates E.
   ERROR_IO_INCOMPLETE в финальном GetOverlappedResult означает pending. Поэтому
   в рамках этой документированной модели нет уже завершившейся релевантной
   namespace-мутации между grant и C. ABA не восстанавливает E. Полученный map
   присутствий относится ко всему C, а не к разным моментам для каждого имени.
3. После получения file handles обычная несовместимая запись/удаление не проходят.
   Если RW handle существовал раньше, acquire отказал. Поэтому каждый скопированный
   присутствующий файл имеет те же bytes/identity в C. До получения защиты его
   содержимое могло меняться: задача не в запрете всей активности, а в едином C.
4. После C результат уже не читает source. Новое имя после C не делает старый
   согласованный C смешанным; включать его в старый draft запрещено. Успех означает
   «этот набор существовал в C», а не «это актуальный source на момент verdict».

Аргумент опирается на документированную R-break/completion семантику и обычные
операции локального NTFS, канонические пути без aliases/mappings и контролируемый
single-main контекст из согласованного дизайна. Это не новая гарантия от raw-disk,
привилегированного вмешательства или нарушающего контракт драйвера. Порядок всех
возможных внутренних interleavings ядра экспериментами не доказан. API-документация
не является проверкой конкретной машины Server/другой ФС; допуск туда требует запуска.

**Вывод:** для исследованного механизма контрпример не найден; он пригоден как
основа узкого implementation PR в указанной модели, но не как уже готовый P3.
Production capture остаётся не реализован. Результат не отменяет обязательный
критерий и не разрешает неизвестные/чужие journals или WAL/SHM.

## Что осталось и минимальный следующий implementation PR

Согласованный raw-срез не доказывает корректность содержимого source, происхождение
journal или восстанавливаемость БД. Проверки допуска P3 и P4 не заменяются epoch.
Fault-actor с ordinary-file операциями не становится поддерживаемым SQLite-клиентом
только из-за успешного raw-среза; требования single-main/известного происхождения
и отказ на WAL/SHM остаются прежними.

Директории нужны обычные права read/list для запроса R; при их отсутствии — отказ,
не изменение source ACL. FILE_FLAG_BACKUP_SEMANTICS используется для открытия
directory handle по CreateFileW, привилегии не включаются. Не требуется запись в
source directory для резервирования имён. Возможен консервативный отказ из-за
нерелевантного изменения метаданных каталога: нельзя исправлять его отключением
Windows-настроек или скрытым rearm.

Один узкий PR: production one-shot R-epoch guard + сбор неизменяемого набора
handles/presence/identity, явная точка C и отказ на invalid/unknown. В нём обязательны:

- строгая привязка к descriptor и Windows directory/file identity, отказ от
  unsupported/alias-наборов; не переносить доверие к fixture из тестов в API;
- явный владелец pending I/O, event/OVERLAPPED buffers, file handles и maintenance
  gate по P2; bounded cancel/retry без освобождения buffers до completion;
- fault-tests failed grant/GetOverlappedResult/cancel/timeout/cleanup и потеря
  процесса; отказ без выдачи частичного результата и сохранение ошибок тела;
- постоянные barrier-тесты тех же окон и ABA, whole-set oracle, неизменность
  source. Без production evidence directory/manifest/CAPTURED и без P4.

После review этого guard — оставшаяся часть P3: private LocalAppData/ACL,
evidence copy, manifest с явной семантикой C, durable completion marker и
проверки process-crash на каждой границе публикации. Исследование не доказало
атомарность/права/ENOSPC/crash-safety production publication и не заявляет готовой
гарантии CAPTURED. Новый протокол после-C не должен быть молча заменён обещанием
свежести на публикацию. Нужен самостоятельный review аргумента C до его использования.

## Фактические проверки

Первый epoch-прогон: 13 passed (14.66 s). Расширенный epoch + прежний namespace
набор: 19 passed (16.33 s), включая ABA и настоящее изменение bytes journal.
Это новые исследовательские результаты; прежний полный 419 passed (224.43 s)
и pip check относятся к предыдущему head, а не к новому полному прогону.
Production src/конфигурация/зависимости и старые helpers не менялись, поэтому
полный набор не повторялся. Итоговый повтор после уточнения bounded cleanup и
добавления отдельной verification-копии oracle: **19 passed (17.15 s)**,
`pip check`: `No broken requirements found`. Проверены diff, 154 локальные
ссылки/целевые якоря; исходный guard и алгоритм P1/P2 не менялись. Native cleanup
остаётся только ограниченным исследовательским helper, не production-реализацией.

Среда: Windows 10 x64 10.0.19045, CPython 3.14.10 AMD64, SQLite 3.50.4,
локальный NTFS. Не проверены Server 2019/2022, cross-session/RDP/планировщик,
power loss/физический диск, дополнительные Windows filters и production ACL.
Никакие исходные ACL/привилегии не менялись. Один исследовательский запуск — одна
попытка без rearm; parent barrier waits 10 s, завершение 6 s, cancel completion 5 s,
затем disposable helper exit при неуспехе. Это не подтверждение natural failure
cleanup или production реализации явного владения.
