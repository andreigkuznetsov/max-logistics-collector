# max-logistics-collector

Согласован [упрощённый MVP](docs/analytics-reporting-requirements.md#требования-mvp):
сообщения с номером/похожей записью только в собственном тексте; «Принятые» и
«Требуют уточнения»; исправления только с подтверждением; одно принятое сообщение
даёт одно нарушение. Поиск/граф ответов и объединение/разделение случаев не входят
в новый пользовательский сценарий. Уже сохранённые сообщения, связи и решения
не удаляются. [Короткий план](docs/integration-plan.md) и [матрица разрывов](docs/mvp-requirements-status.md).
Полный договор **не объявлен реализованным**: первый офлайн-этап описан ниже.

Первый [офлайн-экран с двумя вкладками](docs/offline-flights.md) реализован отдельным
функциональным шагом #98: строгий допуск по сохранённому собственному тексту, дате
и каталогу; поиск, подробности и копирование ссылки. Редактор решений и новые отчёты
ещё не реализованы. Экран работает только с явно указанной отдельной копией:

~~~powershell
.\start-offline.cmd --workspace D:\private-demo\saved
~~~

Параметр --ui-offset +03:00 допустим только при отдельно подтверждённом контексте
сохранённого набора. Без необходимого основания номер не становится принятым.

Технический [Qt-прототип сообщений/случаев](docs/desktop-cases.md) на сохранённой
копии существует, но его case-сценарий не является новым MVP. Открытый PR95 не слит
и не должен дальше развивать UX группирования; общие компоненты оцениваются отдельно.
Команды ниже относятся к прежнему прототипу, не к ещё не реализованному новому экрану.

```powershell
.\.venv\Scripts\python.exe -m pip install ".[desktop]"
.\.venv\Scripts\python.exe -m max_logistics_collector.desktop --workspace D:\max-desktop-demo --copy-from D:\snapshots\messages-v4.sqlite3 --enable-cases
# Последующие открытия той же рабочей копии, без миграции:
.\.venv\Scripts\python.exe -m max_logistics_collector.desktop --workspace D:\max-desktop-demo
```

Доступен [экспериментальный E1 entrypoint](docs/e1-runtime.md) для двух ручных
проходов на отдельном хранилище/браузерном профиле. На runtime 8690ee6 выполнены
два реальных прохода: 14 уникальных сообщений, 28 наблюдений, coverage unknown.
[Приёмка и границы доказательств](docs/e1-acceptance.md); это не регулярный сборщик.
Информационный CLI сохраняется.

Первый [предварительный Excel-реестр](docs/message-register.md) читает сохранённый
набор публичным API Store и показывает кандидаты/причины ручной проверки.
Это ограниченный прототип с optional `report`, не статистика нарушений и не
реализация всех [требований MVP](docs/analytics-reporting-requirements.md#требования-mvp).

Текущий перечень возможностей и границ: [статус реализации](docs/implementation-status.md).
[Согласованные требования MVP](docs/analytics-reporting-requirements.md#требования-mvp)
и [актуальный план работ](docs/integration-plan.md) отделяют main от
ещё не слитого рабочего прототипа. Сохранённый набор 806 сообщений не объявляется
полной историей чата или готовой статистикой нарушений.
Библиотечные backup/restore B1–B5 и явное разрешение running (#7) реализованы
и проверены локально на синтетических данных. Регулярный сборщик MAX и B6
отсутствуют; приложение не готово к регулярному сбору или передаче заказчику.
Автоматическое journal recovery отложено, production epoch не используется.

Локальный сбор сообщений MAX для учёта логистических нарушений.

Планируемый стек: Python + Playwright + SQLite.

Текущий статус: библиотечный прототип; регулярный сборщик ещё не реализован.

Первый десктопный экран работает с сохранённой копией; официальный бот и регулярный сбор вне этого этапа.

Проектные контракты шага 2 описаны в [технической документации](docs/README.md).
Реализованы создание/открытие SQLite-БД, исходная v1 и явное расширение v2
происхождения автора, [жизненный цикл запусков](docs/run-lifecycle.md).
Реализовано [первое наблюдение нового сообщения и точный retry](docs/first-observation.md).
Также реализованы [объединение наблюдений и история версий](docs/merge-observations.md).
Доступны [публичные методы чтения сообщений, версий и наблюдений](docs/read-api.md).
Реализованы также [backup/restore B1–B5](docs/implementation-status.md#реализовано-и-проверено-локально)
и [maintenance незавершённых запусков](docs/run-recovery.md).
Код E1 разработан по PR #22; два реальных прохода проверены только
для собранного набора. Полнота периода и регулярная эксплуатация не подтверждены.
[Гарантии открытия БД](docs/storage-schema-v1.md).

## Требования и установка

Целевые платформы — Windows 10 x64, Windows Server 2019 Standard x64
(версия 1809, сборка 17763) и Windows Server 2022 Standard x64
(версия 10.0.20348), CPython 3.14.x. Версии Python до 3.14
и начиная с 3.15 пока не поддерживаются. Версии Playwright и Qt
проверяются отдельно. Окно использует optional desktop (PySide6-Essentials6.11.3);
локально проверяется Windows10 x64 / Python3.14.10, совместимость Windows Server
этим результатом не заявляется.

Установите CPython 3.14 отдельно, затем откройте PowerShell в папке проекта.
Команды не требуют активации окружения и изменения ExecutionPolicy.

```powershell
Set-Location D:\git\max-logistics-collector
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install .
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m max_logistics_collector
.\.venv\Scripts\python.exe -m max_logistics_collector --help
.\.venv\Scripts\python.exe -m max_logistics_collector --version
```

Если обычный CPython распакован локально для проекта и не зарегистрирован
в `py`, создайте окружение прямым вызовом интерпретатора вместо `py -3.14`:

```powershell
.\.local-python\cpython-3.14.10-x64\python.exe -m venv .venv
```

Локальный интерпретатор в `.local-python/` исключён из Git. Официальная
[документация Python](https://docs.python.org/3.14/using/windows.html#offline-installs)
допускает распаковку ZIP обычного runtime без регистрации установки.
Для локальной проверки использован обычный PythonCore CPython 3.14.10 x64 из
[официального манифеста](https://www.python.org/ftp/python/3.14.10/windows-3.14.10.json):
архив `https://www.python.org/ftp/python/3.14.10/python-3.14.10-amd64.zip`,
SHA256 `cc28026a650970cc1570bb127312f1f9634eb67abfe157ae6ca1acbbc627d091`.
Это стандартный runtime, не embeddable и не free-threaded вариант.

Поддерживается запуск установленного пакета. При установке pip может использовать
сеть для получения сборочных зависимостей; установленный CLI работает без сети,
браузера и авторизации MAX. Он не создаёт БД, профили, логи и каталоги данных.
Служебный `__pycache__` Python допускается и исключён из Git.

## Поведение CLI

| Аргументы | Вывод | Код завершения |
| --- | --- | --- |
| Без аргументов, `--help`, `-h` | Русская справка в stdout | 0 |
| `--version` | Имя приложения и установленная версия в stdout | 0 |
| Неизвестный аргумент, включая `--ver` | Русская диагностика в stderr | 2 |

Вывод CLI имеет кодировку UTF-8, включая перенаправление в файл или канал.
При одновременных `--help` и `--version` показывается справка;
неизвестные аргументы всегда приводят к ошибке.

## Разработка и тестирование

Из корня репозитория, после создания окружения:

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[test]"
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m pytest
```

Для проверки обычной установки используйте новое, пустое окружение:

```powershell
py -3.14 -m venv .venv-check
.\.venv-check\Scripts\python.exe -m pip install ".[test]"
.\.venv-check\Scripts\python.exe -m pip check
.\.venv-check\Scripts\python.exe -m pytest
$cliPython = (Resolve-Path .\.venv-check\Scripts\python.exe).Path
Push-Location $env:TEMP
try {
    & $cliPython -m max_logistics_collector --help
    & $cliPython -m max_logistics_collector --version
    & $cliPython -m max_logistics_collector --unknown
    $LASTEXITCODE # ожидается 2
} finally {
    Pop-Location
}
git ls-files
git status --short
```

Тесты проверяют коды завершения, русскую кодировку, соответствие версии
метаданным, отсутствие рабочих файлов и запрет сетевых/внешних вызовов.
Это проверки локального CLI; работа с реальным MAX не проверяется.
Фактическую ОС, архитектуру, patch-версию Python и результаты запусков
следует указывать в отчёте к PR; наличие команд не подтверждает их выполнение.

Фактически проверено: Windows 10 x64, версия 10.0.19045, CPython 3.14.10 AMD64;
обычная установка в новую `.venv`, `pip check`, CLI из каталога вне репозитория
и 14 тестов CLI. На этой машине стандартный каталог pytest в `%TEMP%`
недоступен по ACL, поэтому для запуска тестов использован новый каталог:

```powershell
$testTemp = Join-Path (Get-Location) ('.venv\pytest-' + [guid]::NewGuid())
.\.venv\Scripts\python.exe -m pytest -q --basetemp $testTemp
```

Windows Server 2019 Standard x64 (версия 1809, сборка 17763)
и Windows Server 2022 Standard x64 (10.0.20348) фактически не проверены.

## Совместимость и будущие проверки

Документация CPython 3.14 указывает Windows 10 и новее; поддержка серверных
редакций Windows определяется политикой
[PEP 11](https://peps.python.org/pep-0011/#microsoft-windows).
Это основание для выбора интерпретатора, а не подтверждение запуска приложения
на каждой целевой ОС. Windows Server 2019 Standard x64 (версия 1809,
сборка 17763) и Windows Server 2022 Standard x64 (10.0.20348)
требуют отдельных фактических запусков установки и тестов на серверах.

Для будущего браузерного этапа необходимо отдельно проверить работу после
отключения RDP и запуск по расписанию. На текущем этапе эти сценарии
не реализуются и их работоспособность не заявляется.
