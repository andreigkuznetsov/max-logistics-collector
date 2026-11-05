Issue #7: [run_maintenance](run-recovery.md) добавляет поиск по фильтрам и явное атомарное прерывание при доказанном maintenance ownership. Старый Store.mark_interrupted не является проверкой активности.

B5 добавляет отдельный [координатор](collection-workflow.md): finish succeeded → backup; точный retry завершения реализован только координатором через get_run. Исходный Store.finish_run ниже сохраняет строгий отказ повтора.

# Реализованный этап: жизненный цикл запусков

## Объём

Реализованы RunScope, RequestedPeriod, Adapter/RunStatus/CoverageStatus,
неизменяемый RunRecord, start_run/get_run/finish_run/mark_interrupted.
Схема v1, код DDL, существующие ограничения и preflight не изменены.
Новых runtime-зависимостей нет, информационный CLI сохранён.

После этого этапа реализовано [первое наблюдение и retry](first-observation.md).
Затем добавлено [объединение наблюдений](merge-observations.md). Не реализованы браузер, расписание,
GUI и отчёты. Автоматическое восстановление журналов SQLite отложено; основной
согласованный путь — [проверенный backup/restore](backup-restore.md), без открытия
аварийного исходника ради backup. Безопасное разрешение running остаётся #7.

```python
from max_logistics_collector.storage import open_store, RunScope, RequestedPeriod

with open_store("data/collector.sqlite3", create=True) as store:
    run_id = store.start_run(
        RunScope("max", "max_link", "synthetic-chat"), "browser",
        RequestedPeriod("2030-01-01T00:00:00+03:00", "2030-01-02T00:00:00+03:00"),
    )
    result = store.finish_run(run_id, "succeeded")
    assert result.coverage_status == "unknown"  # Нет доказательства полного периода.
```

Это синтетический пример: родительскую папку готовит вызывающая сторона;
никакого обращения к MAX или запуска браузера в нём нет. Запуск без периода
поддерживается с coverage=unknown. Даты периода могут быть давно прошедшими:
они не заменяют текущее служебное время и не ограничивают допустимость запуска.

## Состояния и время

Полная матрица — [collection.md](collection.md#статусы-запуска-и-полнота),
детали ошибок и валидации — [module-contracts.md](module-contracts.md#точный-контракт-реализованных-запусков).
Терминальные состояния неизменяемы. Повтор завершения — ошибка, не идемпотентный retry.
При потере ответа открыть поддерживаемую БД и вызвать get_run. start_run также
не имеет ключа идемпотентности: повтор создаёт новый запуск; нужно сохранить run_id.
Если ответ start_run потерян до получения ID, безопасный поиск running предоставляет
run_maintenance из Issue #7. Автоматической дедупликации start_run/exactly-once доставки
нет; найденные записи прерываются только явно по новому контракту.

open_store(..., clock=callable) позволяет управлять служебными часами в тестах.
Реальный default — aware datetime.now(UTC); часы проверяются при записи, не при
открытии/чтении. Откат системных часов до начала запуска вызывает отказ завершения,
а не искусственную коррекцию finished_at. Содержимое сообщений нигде не используется.

И start_run, и завершение атомарны. SQL-ошибка после INSERT/UPDATE откатывает
операцию целиком; get_run не делает записей. Область и период не имеют операции UPDATE
в публичном API. Frozen-модели нельзя изменять обычным присваиванием.
Валидация календаря относится к периодам и служебному времени; модель времени
самого сообщения реализована отдельно для входа первого наблюдения. Некорректные даты, попавшие в runs через SQL
в обход API, при чтении вызывают StorageError и не исправляются автоматически.

## Проверки

Только временные файловые БД и синтетические данные, test_storage_runs.py.
Среда: Windows 10 x64 10.0.19045, CPython 3.14.10 AMD64, SQLite 3.50.4.
Windows Server 2019/2022 и реальный MAX не проверялись.

```powershell
.\.venv\Scripts\python.exe -m pip install ".[test]"
$targetTemp = Join-Path (Get-Location) ('.venv\runs-target-' + [guid]::NewGuid())
.\.venv\Scripts\python.exe -m pytest tests/test_storage_runs.py -q --tb=short --basetemp $targetTemp
$fullTemp = Join-Path (Get-Location) ('.venv\runs-full-' + [guid]::NewGuid())
.\.venv\Scripts\python.exe -m pytest -q --tb=short --basetemp $fullTemp
.\.venv\Scripts\python.exe -m pip check
```

Фактический результат: целевые **82 passed**, полный набор **192 passed**,
pip check без ошибок. [Матрица и среда](testing.md#выполненный-этап-запусков).
Синтетическое успешное
завершение/обоснование complete не доказывает полноту реального сбора.
