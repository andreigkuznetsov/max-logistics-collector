# Авторские доказательства ограниченного исправления #80

Исправление автора в PR #59, новый code SHA **7a5ba199123af7ded5d2d3fa447c5806fadac251**; base main **fb2be969e86e336bc47312aea504d81412ad686b**. Baseline общего аудита #79 и дефекта — **7f11ffe3ab3017e7f1e0613a7fa5678a402b4fae**. Исходные отчёт/annex/inventory #79 не изменяются. Этот документ содержит проверки автора, а не результаты независимого reviewer.

## Границы изменения

Runtime delta от7f11: по одному повторному auth/composer/chat guard после recheck_reply и перед quote click в history_reply.confirm_relation и calibration history_reply_probe.execute. Добавлены две guard-последовательности (auth и safe в каждой) и два комментария. Код recheck_reply, fresh full keys/тот же physical node/evidence/source double-copy, Store/schema/backup/B5/Excel, основные guards #71–#73 и input/deadline limits не изменены. Добавлены6regressions и их локальная UI-dynamic fixture; исходные реальные MAX-данные не используются.

Fault injection следует новому native probe #79: только synthetic clipboard copy handler после последнего copy восстанавливает USER DRAFT или добавляет password input. Runtime функции/guards/recheck не подменяются. Direct relation использует штатный SafeReplyAdapter+ReplyDiagnostics и4nativecopies; calibration перед ними подтверждает чат ещё одним navigation-copy (итого5). Флаг late_state_applied требует достижения нужного copy. Штатный сценарий подтверждает SOURCE/наблюдаемый переход; отрицательные требуют quote_clicks0, сохранив draft/auth и закрыв браузер. Для auth calibration проверяется отсутствие post-quote DOM/image evidence; manual-auth stub только отмечает существующий synthetic auth и не выполняет новый quote input.

## Фактические прогоны

| Label | Source/результат | Основание |
| --- | --- | --- |
| baseline-six | Неполный стенд:5failed/1passed/29deselected,12.75s | Direct adapter создан без обязательного ReplyDiagnostics и дал AttributeError. Это ошибка автора стенда, не дополнительный продуктовый дефект и не доказательство #80. Сырой log/XML/meta сохранён |
| baseline-six-corrected | Immutable7f11: **4failed/2passed/29deselected**,15.20s,exit1 | После исправления только fixture все4negative failures точно assert quote_clicks1вместо0: draft/auth в обоих путях. Оба positive cases прошли. Импорт подтверждён из build/pr59-fix/src |
| fixed-native | Исправленный рабочий runtime/tests, затем неизменно закоммиченные как7a5ba19: **17passed/18deselected**,69.73s,exit0,failed/errors/skips0 | Новые6cases + связанные identity/quote/source-reuse, normal pair/calibration, двухпроходный Store/public reopen, destination failures и auth interruption. После этого src/tests не менялись; docs добавлены перед commit |

Авторский fixed-native запуск был до commit на dirty implementation worktree; результат привязан к опубликованному7a5ba19 сохранностью src/tests, а не выдан за запуск gitclean на уже существовавшем commit. Независимый reviewer выполняет собственную проверку exact нового SHA. Неизменённые47/23/8checks системного аудита не повторялись ради нового commit; они остаются результатами аудитора на7f11. Никакого искусственного общего зелёного full-system pytest не составляется.

Baseline command selection: tests/test_history_reply.py -k quote_safety_after_final_copy. Fixed selection: tests/test_history_reply.py -k 'quote_safety_after_final_copy or connected_reply_reuse or native_destination_connected_reuse or changed_quote_evidence or minimal_pair_twice or full_store_session_two_passes or native_destination_failure or auth_after_quote'. Оба используют -q --tb=short -ra -p no:cacheprovider --import-mode=importlib, уникальные TEMP/basetemp/JUnit, actual source import verification. Сырые logs/XML/meta находятся локально build/fix80-artifacts/<label>.*; пользовательские temp paths не включаются в Git.

[Полная tracked fixture и шесть регрессий на exact7a5ba19](https://github.com/andreigkuznetsov/max-logistics-collector/blob/7a5ba199123af7ded5d2d3fa447c5806fadac251/tests/test_history_reply.py).

## Воспроизводимость

Нужны exact checkouts нового7a5ba19 (W) и старого7f11 (S), Python3.14 с test/report/experiment зависимостями и уже установленный matching Chromium. Поменять R/W/S/P только при другом размещении. Ни browser downloads, ни авторизации, ни реальных профилей. Runner копирует tracked tests из W в новый TEMP без изменения их байтов; PYTHONPATH указывает на S для baseline, на W для fixed. Старый source/tests checkout не изменяется. GIT_DIR/GIT_WORK_TREE привязаны к фактически выбранному runtime; expected failures не скрываются.

Сохранить следующий блок в build/fix80-artifacts/run-tests.py и выполнить:

```powershell
& build/audit-fixes-venv/Scripts/python.exe -B build/fix80-artifacts/run-tests.py baseline baseline-six-corrected tests/test_history_reply.py -k quote_safety_after_final_copy
& build/audit-fixes-venv/Scripts/python.exe -B build/fix80-artifacts/run-tests.py fixed fixed-native tests/test_history_reply.py -k 'quote_safety_after_final_copy or connected_reply_reuse or native_destination_connected_reuse or changed_quote_evidence or minimal_pair_twice or full_store_session_two_passes or native_destination_failure or auth_after_quote'
```

```python
from pathlib import Path
from hashlib import sha256
from uuid import uuid4
import subprocess,os,json,tempfile,time,sys,xml.etree.ElementTree as ET
R=Path('D:/git/max-logistics-collector');W=R/'build/first-register/build/catalog-import/build/reply-links';S=R/'build/pr59-fix' if sys.argv[1]=='baseline' else W;E=R/'build/fix80-artifacts';E.mkdir(exist_ok=True)
P=R/'build/audit-fixes-venv/Scripts/python.exe'
scratch=Path(tempfile.gettempdir())/('pr59-integration-'+uuid4().hex);scratch.mkdir()
for f in subprocess.check_output(['git','-c','safe.directory='+W.as_posix(),'-C',str(W),'ls-files','tests'],text=True).splitlines():
 p=scratch/f;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes((W/f).read_bytes())
(scratch/'.playwright').mkdir()
env=dict(os.environ,PYTHONUTF8='1',PYTHONIOENCODING='utf8',PYTHONDONTWRITEBYTECODE='1',PYTHONPATH=str(S/'src'),PLAYWRIGHT_BROWSERS_PATH=str(R/'.playwright/browsers'),INTEGRATION_LINK=str(scratch/'.playwright/browsers'),INTEGRATION_CACHE=str(R/'.playwright/browsers'))
subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command','New-Item -ItemType Junction -Path $env:INTEGRATION_LINK -Target $env:INTEGRATION_CACHE -ErrorAction Stop | Out-Null'],env=env,check=True,capture_output=True)
imports=subprocess.check_output([str(P),'-c','import max_logistics_collector.storage.sqlite as s;print(s.__file__)'],env=env,cwd=scratch,text=True).strip();assert str(S/'src') in imports
env.update(GIT_DIR=subprocess.check_output(['git','-c','safe.directory='+S.as_posix(),'-C',str(S),'rev-parse','--absolute-git-dir'],text=True).strip(),GIT_WORK_TREE=str(S),GIT_CONFIG_COUNT='1',GIT_CONFIG_KEY_0='safe.directory',GIT_CONFIG_VALUE_0=str(S))
label=sys.argv[2];tests=sys.argv[3:]
cmd=[str(P),'-m','pytest',*tests,'-q','--tb=short','-ra','-p','no:cacheprovider','--import-mode=importlib','--basetemp',str(scratch.with_name(scratch.name+'-data')),'--junitxml',str(E/(label+'.xml'))]
start=time.monotonic()
with (E/(label+'.log')).open('wb') as log:r=subprocess.run(cmd,cwd=scratch,env=env,stdout=log,stderr=subprocess.STDOUT)
meta={'exit_code':r.returncode,'elapsed_s':time.monotonic()-start,'command':cmd,'imports':imports,'scratch':str(scratch),'max_started':False,'user_data_used':False,'summary':ET.parse(E/(label+'.xml')).find('testsuite').attrib}
(E/(label+'-meta.json')).write_text(json.dumps(meta,indent=2),encoding='utf8');print(json.dumps(meta));print((E/(label+'.log')).read_text(encoding='utf8')[-10000:]);raise SystemExit(r.returncode)

```

MAX, пользовательские сообщения/БД/HTML/книги/профили/авторизация не открывались. Все browser requests локально fulfilled, contexts непостоянные и закрываются finally. Проверки только synthetic/TEMP; штатная полнота/поздние ответы/GUI/регулярный сбор и real MAX не принимаются. Merge/закрытия Issue не выполняются; Development не добавляется, Refs #58 сохраняется. Независимое заключение о #80 и условии #79 публикуется отдельным supplement, а не выводится автором из числа passed.
