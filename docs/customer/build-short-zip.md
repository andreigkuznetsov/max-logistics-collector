# Короткий автономный ZIP для Windows x64

Сборочный вход состоит из полного Git-репозитория, проверенного runtime-commit,
точного commit упаковки и прежнего доверенного ZIP с комплектными зависимостями.
Для 2026.11.22.5 SHA-256 исходного ZIP
`f01d25cee623c2eae365b4d6866a61df611b2e2655710f3577f5f74bcad3608b`.
Не изменяйте имена и содержимое библиотек Python или файлов Chromium.
Используйте общий build registry. Каждая новая выгрузка runtime получает
отдельный номер, повторная упаковка той же выгрузки сохраняет её номер.

~~~powershell
python -B tools/prepare_app_artifact.py --repo <repo> --revision <runtime-sha> --output <artifact>
python -B tools/build_customer_zip.py --repo <repo> --artifact <artifact> --delivery-revision <packaging-sha> --seed <verified-zip> --seed-sha256 <sha256> --output <new-folder>
~~~

Получится MLC-<номер>.zip и SHA256-MLC-<номер>.txt. В ZIP файлы лежат
непосредственно в выбранной папке, без внешнего каталога. Скрипт сверяет
Git-содержимое runtime, зависимости и имена, ограничивает длину относительного
пути 180 символами и записывает SHA-256 каждого доставляемого файла.
Порядок файлов и временные метки ZIP фиксированы. Повтор с теми же
артефактом, seed и commit упаковки на том же Python/zlib даёт тот же ZIP.

До публикации извлеките в «Загрузки» с именем ZIP и в пустую
%LOCALAPPDATA%\MLC. Сверьте полный состав и SHA-256 с манифестом.
В отчёте указывайте отдельно мастер Проводника и Shell CopyHere,
версию Windows, наличие системного Python, проверки VBS/CMD, импорта,
диагностики и локальных браузерных сценариев.


Для полного комплекта 0.2.0 runtime и клиентские запускатели берутся из
одного проверенного исходного commit. Первый запуск предлагает создать
пустое хранилище; импорт блокируется при существующей регистрации.
Сетевой перенос использует отдельный приватный ZIP и новую авторизацию.

## Повтор затронутых групп на Windows

В рабочем окружении Python 3.14 установите тестовые зависимости проекта.
Используйте совместимый кеш Playwright из распакованной поставки либо
из тестового окружения. Переменная MLC_TEST_PLAYWRIGHT_BROWSERS задаёт кеш для тестов и дочерних
процессов. При её отсутствии применяется стандартная настройка Playwright.

~~~powershell
$env:PYTHONPATH = (Resolve-Path src).Path
$env:MLC_TEST_PLAYWRIGHT_BROWSERS = $bundledBrowsers
python -B -m pytest -p no:cacheprovider --basetemp $newTestDirectory tests/test_customer_delivery.py tests/test_network_refresh.py tests/test_saved_flights.py tests/test_offline_excel.py tests/test_collection_workflow.py tests/test_desktop_login.py tests/test_offline_desktop.py::test_light_saved_window_keeps_text_readable tests/test_reply_diagnostics.py tests/test_unread_day_regression.py::test_observed_day_span_without_capsule_class tests/test_diagnostic_navigation.py::test_naiti_search_requires_one_sidebar_field
~~~

Укажите абсолютные пути к существующему кешу и к новому тестовому каталогу.
Тесты входа используют локальные фикстуры, отдельные профили и подмену
сетевого ответа браузера. Сбор из рабочего чата не требуется.
