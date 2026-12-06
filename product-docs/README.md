# Сборщик MAX. Бизнес- и системная документация

Комплект описывает частную сборку `0.2.0 / 2026.12.06.5`. Исходный коммит сборки — `411e43e99170112b78057913c1092a5f9a5f832e`.

- [Путеводитель для бизнес-аналитика](BA_Navigator.docx). Роли, критерии готовности, связи US → UC → требования и правила подсчёта.
- [Навигатор проекта для разработчика](Project_Navigator.docx). Слои программы, путь данных, тайм-ауты и точки входа для доработок.

## Бизнес-анализ

| Сценарий | Пользовательская история | Вариант использования |
|---|---|---|
| Обновить сообщения из MAX | [US-01](BA/US.MLC.01_RefreshMessages.docx) | [UC-01](BA/UC.MLC.01_RefreshMessages.docx) |
| Проверить и уточнить рейс | [US-02](BA/US.MLC.02_ReviewFlight.docx) | [UC-02](BA/UC.MLC.02_ReviewFlight.docx) |
| Вести справочник терминалов | [US-03](BA/US.MLC.03_ManageDirectory.docx) | [UC-03](BA/UC.MLC.03_ManageDirectory.docx) |
| Выгрузить отчёт Excel | [US-04](BA/US.MLC.04_ExportExcel.docx) | [UC-04](BA/UC.MLC.04_ExportExcel.docx) |
| Перенести сохранённую историю | [US-05](BA/US.MLC.05_TransferHistory.docx) | [UC-05](BA/UC.MLC.05_TransferHistory.docx) |
| Выгрузить технический отчёт | [US-06](BA/US.MLC.06_ExportDiagnostics.docx) | [UC-06](BA/UC.MLC.06_ExportDiagnostics.docx) |
| Установить локальное обновление | [US-07](BA/US.MLC.07_InstallUpdate.docx) | [UC-07](BA/UC.MLC.07_InstallUpdate.docx) |
| Восстановить резервную копию | [US-08](BA/US.MLC.08_RestoreBackup.docx) | [UC-08](BA/UC.MLC.08_RestoreBackup.docx) |
| Уточнить автора сообщения | [US-09](BA/US.MLC.09_SetManualAuthor.docx) | [UC-09](BA/UC.MLC.09_SetManualAuthor.docx) |
| Войти в MAX | [US-10](BA/US.MLC.10_SignInMax.docx) | [UC-10](BA/UC.MLC.10_SignInMax.docx) |

## Системный анализ

- [WSM](SA/WSM/) — спецификации локальных методов Python. Один файл описывает один метод.
- [FUNC](SA/FUNC/) — спецификации операций слоя хранения SQLite. Один файл описывает одну операцию.

Контракты сверены по доступным исходникам `main` и PR #207/#209. Отличия частной сборки подтверждены её итоговым отчётом. Приёмка полного комплекта на самом Windows 11 остаётся открытой. Основные продуктовые правила приведены в [требованиях R01–R22](../docs/analytics-reporting-requirements.md).
