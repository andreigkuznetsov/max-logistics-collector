# max-logistics-collector

Локальный сбор сообщений MAX для учёта логистических нарушений.

Планируемый стек: Python + Playwright + SQLite.

Текущий статус: подготовка прототипа, сборщик ещё не реализован.

Будущий десктопный интерфейс и официальный бот находятся за пределами первого этапа.

## Требования и установка

Целевая платформа — Windows 10 x64, CPython 3.14.x. Версии Python до 3.14
и начиная с 3.15 пока не поддерживаются. Совместимость будущих Playwright
и PySide6 на этом этапе не заявляется.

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
