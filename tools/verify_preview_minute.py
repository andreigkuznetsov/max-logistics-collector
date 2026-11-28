"""One-minute private acceptance using the packaged, unchanged refresh worker."""
from collections import Counter
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import sys
from threading import Event, Timer
import time
from uuid import uuid4

START = '2026-11-23T14:06:00+03:00'
END = '2026-11-23T14:07:00+03:00'
RESULT = 'MLC-preview-minute-result.json'


def prepare(program, local):
    spec = spec_from_file_location('mlc_delivery', program/'customer_delivery.py')
    delivery = module_from_spec(spec)
    spec.loader.exec_module(delivery)
    identity, _ = delivery.pin(program)
    from max_logistics_collector.history_probe import _outside, load_probe_config, prepare as init
    from max_logistics_collector.private_files import check_private
    client = _outside(local/'MAX-Logistics-Collector-Client')
    workspace = delivery.load_current(client)
    settings = workspace/'refresh-source.json'
    check_private(settings)
    if settings.stat().st_size > 65536:
        raise ValueError('invalid_refresh_source')
    source = json.loads(settings.read_bytes())
    browser = _outside(Path(source['browser_workspace']))
    if source.get('kind') != 'max' or browser != workspace.parent/'browser':
        raise ValueError('invalid_refresh_source')
    config, _, scope, _ = load_probe_config(browser)
    if source['chat_id'] != scope.chat_id:
        raise ValueError('invalid_refresh_source')
    diagnostic = local/('MLC-Minute-'+uuid4().hex[:8])
    init(diagnostic)
    (diagnostic/'dom-contract.json').write_bytes((browser/'dom-contract.json').read_bytes())
    config = dict(config,dom_contract=str(diagnostic/'dom-contract.json'))
    (diagnostic/'config.json').write_text(json.dumps(config,ensure_ascii=True),encoding='utf-8')
    return identity, diagnostic, scope.chat_id


def manual_login(root):
    import msvcrt
    from playwright.sync_api import sync_playwright
    from max_logistics_collector.access import session_gate
    from max_logistics_collector.history_reply_probe import require_authenticated
    with session_gate(profile_dir=root,mode='maintenance',timeout=0), sync_playwright() as engine:
        context = engine.chromium.launch_persistent_context(str(root/'browser-profile'),headless=False,
            channel='chromium',accept_downloads=False,timeout=30000,args=['--disable-background-networking'])
        try:
            page = context.pages[0] if context.pages else context.new_page()
            page.goto('https://web.max.ru',wait_until='domcontentloaded',timeout=30000)
            print('Войдите в MAX в отдельном окне. После появления списка чатов нажмите Enter здесь. Esc — отмена.',flush=True)
            deadline = time.monotonic()+600
            while time.monotonic()<deadline and not page.is_closed():
                if msvcrt.kbhit():
                    key=msvcrt.getwch()
                    if key=='\x1b':
                        return False
                    if key=='\r':
                        require_authenticated(page)
                        return True
                time.sleep(.1)
            return False
        finally:
            context.close()


def preview_events(root):
    # The standard worker keeps private local traces, including data not safe for
    # support. Read only the fixed event labels, and send no trace or contents.
    paths = list((root/'reports').glob('refresh-supervised-*/browser-*/events.jsonl'))
    if not paths:
        return None
    count = 0
    for path in paths:
        try:
            if path.stat().st_size>32*1024*1024:
                return None
            with path.open(encoding='utf-8') as stream:
                for line in stream:
                    event = json.loads(line)
                    count += event.get('stage')=='read_window_rescan' and event.get('reason')=='media_preview_materialized'
        except (OSError,ValueError,AttributeError):
            return None
    return count


def run_minute(source):
    from max_logistics_collector.message_refresh import RefreshCancelled
    from max_logistics_collector.refresh_process import collect_support_attempts
    from max_logistics_collector.refresh_state import gaps
    from max_logistics_collector.storage import RequestedPeriod
    from max_logistics_collector.support_details import REASONS, EXCEPTIONS, enum, exception_record
    period = RequestedPeriod(START,END)
    cancel = Event()
    timer = Timer(180,cancel.set)
    checked=[]; keys=Counter(); skipped=set(); unidentified=False; errors=0
    stop=None; failure=None
    timer.start()
    try:
        with collect_support_attempts() as attempts:
            try:
                with source.open(period,cancel,lambda event:None) as batches:
                    for batch in batches:
                        checked.extend(batch.checked)
                        keys.update(o.key for o in batch.observations)
                        errors+=len(batch.errors)
                        for problem in batch.card_problems:
                            if problem.get('result')=='skipped':
                                if problem.get('identity')=='confirmed':
                                    skipped.add(problem['id'])
                                else:
                                    unidentified=True
                            elif problem.get('result')=='stopped':
                                errors+=1
            except RefreshCancelled:
                stop='diagnostic_deadline'
            except Exception as error:
                stop='reader_error'
                failure=exception_record(error)
    finally:
        timer.cancel()
        timer.join()
    counts = preview_events(source.root)
    status = 'minute_complete' if keys and not gaps(period,checked) and not (errors or skipped or unidentified or stop) else 'minute_incomplete'
    return dict(outcome=status, unique_messages=len(keys), observation_count=sum(keys.values()),
        repeated_observations=sum(n-1 for n in keys.values()), skipped_messages=None if unidentified else len(skipped),
        checked_intervals=len(checked), period_fully_checked=status=='minute_complete',
        preview_reenumerations=counts, preview_seen=None if counts is None else counts>0,
        stop_reason=stop or enum(getattr(source,'stop_reason',None),REASONS|EXCEPTIONS),
        failure=failure, attempts=[{k:row.get(k) for k in ('number','stage','reason','recovery_scheduled','worker_reaped')}
                                  for row in attempts])


def main(program):
    output=program/RESULT
    report=dict(format=1,requested_period=[START,END],stored_messages=0,outcome='setup_failed')
    try:
        stream=output.open('x',encoding='utf-8')
    except FileExistsError:
        print('Отчёт уже существует. Попытка не запущена.')
        return 1
    with stream:
        json.dump(report,stream,ensure_ascii=True)
        stream.flush()
        stage='setup'
        try:
            local=Path(os.environ['LOCALAPPDATA'])
            identity, workspace, chat_id=prepare(program,local)
            report.update(build=identity['build'], source_sha=identity['runtime_sha'],
                          diagnostic_profile=workspace.name, windows_build=sys.getwindowsversion().build)
            stage='manual_login'
            if manual_login(workspace):
                stage='minute_read'
                from max_logistics_collector.refresh_sources import MaxSource
                source=MaxSource(dict(chat_id=chat_id,browser_workspace=str(workspace)))
                print('Идёт чтение с 14:06:00 до 14:07:00 МСК.',flush=True)
                report.update(run_minute(source))
            else:
                report.update(outcome='cancelled',reason_code='manual_login_not_confirmed')
        except (Exception,KeyboardInterrupt) as error:
            report.update(stage=stage,error_type=type(error).__name__,reason_code='acceptance_stopped')
        finally:
            stream.seek(0)
            stream.truncate()
            json.dump(report,stream,indent=2,ensure_ascii=True)
            stream.flush()
            os.fsync(stream.fileno())
    print('Итог: '+report['outcome']+'. Передайте только '+RESULT,flush=True)
    return 0 if report['outcome']=='minute_complete' else 1


if __name__=='__main__':
    import multiprocessing
    multiprocessing.freeze_support()
    raise SystemExit(main(Path(__file__).resolve().parent))
