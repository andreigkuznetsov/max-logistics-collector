# О программе, версия, сборка и значок

Итерация [#113](https://github.com/andreigkuznetsov/max-logistics-collector/issues/113)
начинается от main0bd550d8880f01c34a16e0ec6520014230541ea8 после PR112.
Границы: About/общий icon/метаданные артефакта/новое демо и ярлык. Бизнес-правила,
БД/схемы/ledger/расчёты/исторические решения и источники MAX не меняются. Получение
свежего отчёта, расписание, трей и полная упаковка EXE остаются следующими этапами.

## Общая идентичность

app_identity.py содержит имя «Контроль качества загрузки», автора, Telegram,
точное описание и чтение version/build. application_ui.py задаёт QApplication
имя/версию, общий multi-resolution icon и Windows AppUserModelID
MaxLogisticsCollector.LoadingQuality до появления main. Приложение не меняет
реестр или пользовательские настройки Windows. Оба прикладных main используют
один helper; Qt-диалоги наследуют app icon, системные Windows dialogs не переделаны.

В D:/git/analysis-qa-orchestrator только прочитаны app/app_identity.py, его tests,
EXE spec и portable script: подход с единым модулем публичной идентичности принят
как образец. Его фиксированные VERSION/BUILD не копировались, сам проект не менялся.

## Версия и воспроизводимая сборка

Принята простая схема, поскольку у collector прежде был runtime_sha демо,
но отдельного номера сборки не было:

- Версия продукта берётся из `[project].version` pyproject.toml выбранного commit.
  Сейчас это **0.1.0**, не1.0.0 и не утверждение о готовности полного MVP.
- Номер сборки: **N-gHHHHHHHHHHHH**, гдеN — `git rev-list --count` точного source
  commit, H — первые12символов его полного SHA. Для одного commit результат
  воспроизводим, без текущего времени, ручного счётчика или подстановки demo-чисел.
  Shallow Git history отклоняется, чтобыN не зависел от неполного clone.
- tools/prepare_app_artifact.py экспортирует package из Git blobs точного commit,
  читает его project metadata и автоматически пишет data/application-build.json
  с schema_version1/version/build/source_commit/revision_count. Файл и его hash
  входят в артефакт, исходная папка проекта не изменяется.
- About читает этот неизменяемый resource. При запуске Git/сеть/subprocess не нужны,
  номер не генерируется заново. Demo manifest повторяет version/build как проверяемое
  описание артефакта; launcher сверяет его с package resource перед показом main.
- В source checkout без подготовленного артефакта известна версия из pyproject,
  но сборка отображается «нет данных». Installed metadata используется только
  если distribution действительно содержит загруженный module. При повреждённом
  build resource недостоверные поля отображаются «нет данных», числа не выдумываются.

Для подготовки нового артефакта:

```powershell
python tools/prepare_app_artifact.py --output D:\private-artifact-new
```

Артефакт содержит src, project metadata, README, launcher и manifest. Generated
build resource не коммитится; версия в pyproject остаётся единственным исходным
источником версии. PNG/ICO/JSON включены в setuptools package-data. Существующей
tracked конфигурации EXE/PyInstaller в collector нет, новая EXE упаковка здесь не
добавляется. app.ico уже доступен упаковке в data/identity для будущего этапа.

## Окно и доступность

Кнопка «О программе» находится справа в существующей шапке main. На обычной ширине
кнопки занимают одну строку прежней высоты, без потери строки таблицы. При сужении
действия шапки переносятся по ширине. Нижние действия и строки таблиц не меняются.

About: крупный PNG слева; справа имя, версия и отдельная сборка; разделитель;
«Автор: Андрей Кузнецов», кликабельный «Telegram: @andreikuzn»; ниже точное описание.
Только короткие тире, без дополнительного подзаголовка и пояснений про demo-номера.
«Закрыть» справа снизу; кнопка, Escape и Windows SC_CLOSE закрывают только диалог.
Общий CONTROL_STYLE сохраняет естественные размеры/скругление/состояния/focus.
Telegram получает Tab-focus; Enter, numpadEnter, Space и мышь передают только
https://t.me/andreikuzn в QDesktopServices. Автоматические проверки перехватывают
этот вызов, не открывают браузер/Telegram и ничего не отправляют.

## Исходные изображения

Только loading-quality-logo-final.zip, SHA256
6afc60a76c3a7ccf1cf08a5ea087e938067625bb2562c440676fe0ce5b3828ea.
Все10изображений скопированы byte-for-byte в data/identity; их размеры и hashes —
provenance.json. ИконкиPNG16/24/32/48/64/128/256/512 используют исходные alpha;
16pxPNG имеет indexed palette+tRNS, остальныеRGBA. app.ico содержит семь исходных
кадров16/24/32/48/64/128/256. Master1254px также сохранён, не перерисован.
QIcon строится из PNG bytes package resources, без внешнего пути/cwd. About выбирает
PNG нужного разрешения через QIcon с фактическимDPR, сохраняя пропорции/прозрачность.
Трей не реализован; тот же app.ico предназначен будущей фоновой итерации.

## Отдельное демо

```powershell
python tools/prepare_offline_demo.py --source-workspace D:\accepted-demo\saved --output D:\new-demo
```

Требуется Windows и текущий Python с desktop/report extras; можно указать --python.
Инструмент не перезаписывает существующий каталог, не создаёт приватную БД внутри
Git и не помещает новое демо в source workspace. Runtime экспортируется из точного
зафиксированногоHEAD, source/tests/tools не подменяются незакоммиченным содержимым.
create_copy читает исходный завершённый SQLite только для новой регистрации;
решения/история копируются, источник не открывается для записи. Отсутствие sidecars
и неизменность source hash/size/mtime проверяются существующим контрактом.

Создаются новое saved, runtime/manifest, start-demo.cmd и .lnk. Ярлык указывает
на pythonw.exe, аргументы `-I -B runtime/launch-demo.py`, рабочую папку нового демо
и app.ico из его runtime. CMD — запасной маршрут с тем же runtime. Метка содержит
version и build. Прежние демо/БД/книги/docs.zip не обновляются. Демонстрационная
сборка не является автономным EXE/installable release.

## Проверки и ручная приёмка

Адресные проверки: метаданные/повторяемость/ошибки без fake fallback, exact PNG/ICO,
native Qt About/keyboard URL/close/текст/layout, наследование и Win32 HICON всех
существующих прикладных dialogs. QT_SCALE_FACTOR=1/1.25/1.5 и фактическийDPR
фиксируются отдельно от Windows display settings; глобальное переключение масштаба
Windows и переход между мониторами не заявляются проверенными автоматически.
Фактические .lnk/CMD/taskbar/версия после restart и screenshot фиксируются в PR.

Ручная приёмка нового этапа пользователем ещё ожидается:

1. Запустить новый ярлык, открыть About; сверить логотип, имя, автора и описание.
2. Сверить отдельные version/build с меткой демо, закрыть и перезапустить: числа те же.
3. Tab до Telegram, Enter для ссылки; «Закрыть», Escape и крестик не закрывают main.
4. Проверить значки header/taskbar/ярлыка и обычную/узкую компоновку.

Независимый exact-SHA review обязателен. Системный checked111 остаётся
2f879527f7cb45cf0b029ad42ca7ff81c561e4fc: после него по фактическому diff один
рабочий PR112/0bd550d8. Новый PR дал бы2. Это presentation/artifact-identity шаг,
без новой бизнес-схемы/auth/ledger/состояний и без релиза; нового общего аудита без
дополнительного основания нет. Review отдельно оценивает применимость111 к diff.
