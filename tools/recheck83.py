"""One explicitly authorized, private, read-only comparison sample. Refs #83."""
from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path
import argparse
import csv
import importlib.metadata
import json
import os
import re
import shutil
import subprocess
import sys
import time

RUNTIME = 'a902b0b746894daa7b739d1a3f66029240d682b8'
MANIFEST_HASH = 'd03d85e94f0bf8c81a86fa6f42572b56ced77620699550d0047e8eb8e45d8ed3'
PILOT_S, BATCH_S, FINAL_S = 180, 720, 60


class Stop(RuntimeError):
    pass


def digest(path):
    with Path(path).open('rb') as stream:
        h = sha256()
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(chunk)
        return h.hexdigest()


def file_state(path):
    path = Path(path)
    s = path.stat()
    if path.is_symlink() or s.st_file_attributes & 0x400:
        raise Stop('source_link_forbidden')
    return dict(path=str(path), size=s.st_size, mtime_ns=s.st_mtime_ns, sha256=digest(path))


def git(root, *args):
    return subprocess.check_output(['git', '-c', 'safe.directory=' + str(Path(root).resolve()),
                                    '-C', str(root), *args], text=True).strip()


def verify_runtime(root):
    if git(root, 'rev-parse', 'HEAD') != RUNTIME:
        raise Stop('runtime_head_changed')
    if git(root, 'status', '--porcelain', '--', 'src', 'pyproject.toml', 'requirements.txt'):
        raise Stop('runtime_dirty')


def build_contract(contract):
    fields = ('message','day','text','clock','menu_button','chat_title','context_target','context_media')
    return replace(contract, **{f:re.sub(r'\.svelte-[A-Za-z0-9_-]+','',getattr(contract,f))
                                for f in fields if getattr(contract,f) is not None},
                   timeline='.history .scrollListScrollable', author=None, calendar_year=None,
                   timeout_ms=30000, max_scrolls=1)


def publish_final(writer, report, final_start, *, clock=None):
    # A file cannot measure its own completed fsync. Do not claim a final false
    # overrun before that barrier. The caller captures the post-barrier verdict
    # from stdout separately; no further result-file writes occur in the child.
    clock = clock or time.monotonic
    report['finalization_s_before_report'] = clock() - final_start
    report['finalization_verdict'] = 'pending_final_report_write'
    before_write = clock()
    writer.write('report.json', report)
    ended = clock()
    elapsed = ended - final_start
    return dict(status='stopped' if elapsed > FINAL_S else report['status'],
                finalization_s=elapsed, final_report_write_s=ended-before_write,
                finalization_overrun=elapsed > FINAL_S,
                timing_scope='through durable report write; stdout transport excluded',
                all_result_files_persisted=True)


def validate_manifest(rows):
    if len(rows) != 21 or [r['label'] for r in rows] != ['P01'] + [f'B{i:02}' for i in range(1, 21)]:
        raise Stop('sample_shape_changed')
    keys = [json.dumps(r['key'], sort_keys=True) for r in rows]
    if len(set(keys)) != 21 or sum(bool(r['known_text_difference']) for r in rows[1:]) != 1:
        raise Stop('sample_identity_or_known_difference_changed')
    if not rows[-1]['known_text_difference']:
        raise Stop('known_difference_not_B20')
    scope = {tuple(r['key'][f] for f in ('source_system', 'identity_namespace', 'chat_id')) for r in rows}
    if len(scope) != 1:
        raise Stop('foreign_scope')
    for row in rows:
        if not row['expected_saved_version']['author_name']:
            raise Stop('baseline_author_unavailable')
        for name, field in [('text', 'text'), ('author', 'author_name')]:
            expected = sha256(json.dumps(row['expected_saved_version'][field], ensure_ascii=False).encode()).hexdigest()
            if expected != row[f'expected_{name}_sha256']:
                raise Stop('baseline_hash_changed')
    return rows


class Writer:
    """Durable result barriers; a failed barrier never grants another UI action."""
    def __init__(self, root):
        self.root = Path(root)
        self.number = 0

    def write(self, name, value):
        target = self.root / name
        pending = target.with_name(target.name + '.pending')
        with pending.open('x', encoding='utf-8', newline='\n') as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2)
            stream.write('\n'); stream.flush(); os.fsync(stream.fileno())
        os.replace(pending, target)

    def save(self, name, value):
        self.number += 1
        self.write(f'diagnostics/{self.number:05}-{Path(name).name}', value)


def comparison(row, value, cycle):
    if value['key'] != row['key'] or not value.get('safe'):
        raise Stop('reading_identity_or_safe_state_lost')
    old = row['expected_saved_version']
    result = dict(label=row['label'], cycle=cycle, key=row['key'],
                  old_text=old['text'], current_text=value['text'],
                  old_author=old['author_name'], current_author=value['author'],
                  current_author_origin=value['author_origin'],
                  historical_author_origin=row['historical_author_origin'],
                  text_equal=old['text'] == value['text'],
                  author_equal=old['author_name'] == value['author'],
                  navigation_s=value['navigation_s'], reading_s=value['reading_s'],
                  known_text_difference=row['known_text_difference'])
    result['outcome'] = 'match' if result['text_equal'] and result['author_equal'] else 'difference'
    return result


def sample(rows, read, writer, *, clock=time.monotonic, start=None):
    """No outer retry: reviewed runtime operations own the three shared attempts."""
    validate_manifest(rows)
    start = clock() if start is None else start
    report = dict(status='running', completed=[], partial=None, coverage='unknown',
                  budgets_s=[PILOT_S, BATCH_S, FINAL_S], max_completed_readings=22)
    def persist(): writer.write('report.json', report)
    def one(row, cycle, deadline):
        if clock() >= deadline:
            raise Stop('phase_budget_exhausted')
        if len(report['completed']) >= 22:
            raise Stop('reading_limit')
        report['partial'] = dict(label=row['label'], cycle=cycle, stage='before_read')
        persist()  # Must succeed BEFORE any target input.
        value = read(row, cycle, deadline)
        report['partial']['stage'] = 'read_returned'
        report['partial']['value'] = value
        persist()
        if clock() > deadline:
            raise Stop('phase_budget_exhausted_after_read')
        result = comparison(row, value, cycle)
        writer.write(f'read-{row["label"]}-{cycle}.json', result)
        report['completed'].append(result)
        report['partial'] = None
        persist()
        return value
    try:
        first = one(rows[0], 1, start + PILOT_S)
        second = one(rows[0], 2, start + PILOT_S)
        if any(first[f] != second[f] for f in ('key', 'text', 'author')):
            raise Stop('pilot_readings_disagree')
        # Baseline differences alone do not fail the pilot or batch.
        batch_end = min(clock() + BATCH_S, start + PILOT_S + BATCH_S)
        for row in rows[1:]:
            one(row, 1, batch_end)
        report['status'] = 'sample_completed'
    except BaseException as error:
        report.update(status='stopped', error_type=type(error).__name__, error=str(error),
                      error_notes=list(getattr(error, '__notes__', [])))
        persist()
        raise
    finally:
        report['elapsed_action_s'] = clock() - start
        persist()
    return report


def make_resolver(adapter, save):
    from max_logistics_collector.reply_author import ReplyAuthorResolver
    from max_logistics_collector.ui_recovery import run_ui, restore_after_error
    class BoundedResolver(ReplyAuthorResolver):
        def find(self, key, text, **options):
            options['allow_scroll'] = False
            found = []
            def action(): found.append(super(BoundedResolver, self).find(key, text, **options))
            try:
                return run_ui(self.a, 'recheck_field_lookup', action,
                              lambda wait: found[-1] if found else None,
                              lambda error: restore_after_error(self.a, error))
            except BaseException:
                for node in found: node.dispose()
                raise
    return BoundedResolver(adapter, save=save)


def read_target(adapter, row, cycle, deadline, writer):
    from max_logistics_collector.chat_navigation import ChatNavigator
    from max_logistics_collector.storage import MessageKey
    from max_logistics_collector.message_lookup_time import saved_lookup_time
    from types import SimpleNamespace
    from max_logistics_collector.ui_recovery import UITargetLost
    key = MessageKey(**row['key'])
    version = row['expected_saved_version']
    expected_time = saved_lookup_time(SimpleNamespace(**version), confirmed_ui_offset=row['ui_offset'])
    resolver = make_resolver(adapter, writer.save)
    adapter.deadline = deadline
    nav = ChatNavigator(adapter, deadline=min(deadline, time.monotonic() + 90),
                        save=lambda value: writer.save('navigation.json', value))
    began = time.monotonic()
    writer.save('partial-stage.json',dict(label=row['label'],cycle=cycle,stage='navigation',started=began))
    try:
        nav_result = nav.open_message(row['link'], version['text'], expected_time=expected_time,
                                     match_saved_text=False)
    except BaseException as error:
        try: writer.save('partial-timing.json',dict(label=row['label'],cycle=cycle,stage='navigation_failed',
                            navigation_s=time.monotonic()-began,reading_s=0,error_type=type(error).__name__,
                            error=str(error),error_notes=list(getattr(error,'__notes__',[]))))
        except BaseException as secondary: error.add_note('partial_timing_save_failed: '+str(secondary))
        raise
    navigation_s = time.monotonic() - began
    adapter.deadline = deadline
    if not nav_result.get('message_confirmed') or nav_result.get('fresh_message_id') != key.source_message_id:
        raise Stop('navigation_key_unconfirmed')
    current_text = nav_result['current_own_text']
    read_start = time.monotonic()
    writer.save('partial-stage.json',dict(label=row['label'],cycle=cycle,stage='reading',
                                        navigation_s=navigation_s,started=read_start,current_text=current_text))
    witness = final = None
    try:
        witness = resolver.find(key, current_text, expected_time=expected_time)
        author = resolver.resolve(key, current_text, expected_time=expected_time)
        if not author.target_confirmed or author.author is None:
            raise Stop('author_unconfirmed:' + str(author.unknown_reason))
        final = resolver.find(key, current_text, expected_time=expected_time)
        if not witness.evaluate('(n,current)=>n.isConnected&&n===current', final):
            raise UITargetLost('sample_card_rebound', 1)
        if resolver.current_text(final) != current_text:
            raise UITargetLost('sample_text_changed_during_read', 1)
        resolver.safe()
        value = dict(key=asdict(key), text=current_text, author=author.author.name,
                     author_origin=author.author.origin, safe=True,
                     navigation_s=navigation_s, reading_s=time.monotonic() - read_start)
        writer.save('reading-evidence.json', value)
        return value
    except BaseException as error:
        try: writer.save('partial-timing.json',dict(label=row['label'],cycle=cycle,stage='reading_failed',
                            navigation_s=navigation_s,reading_s=time.monotonic()-read_start,
                            current_text=current_text,error_type=type(error).__name__,error=str(error),
                            error_notes=list(getattr(error,'__notes__',[]))))
        except BaseException as secondary: error.add_note('partial_timing_save_failed: '+str(secondary))
        raise
    finally:
        if final is not None: final.dispose()
        if witness is not None: witness.dispose()


def export_table(root, report):
    fields = ['label', 'cycle', 'full_id', 'outcome', 'old_text', 'current_text', 'old_author',
              'current_author', 'text_equal', 'author_equal', 'navigation_s', 'reading_s']
    with (root / 'comparisons.csv').open('x', encoding='utf-8-sig', newline='') as stream:
        out = csv.DictWriter(stream, fieldnames=fields); out.writeheader()
        for value in report['completed']:
            out.writerow({f: json.dumps(value['key'], ensure_ascii=False) if f == 'full_id'
                          else json.dumps(value.get(f),ensure_ascii=False) if f in ('old_text','current_text')
                          else value.get(f) for f in fields})
        stream.flush(); os.fsync(stream.fileno())


def main(argv=None):
    parser = argparse.ArgumentParser(allow_abbrev=False)
    for name in ('runtime', 'manifest', 'history', 'output', 'browsers'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--run-max', action='store_true')
    args = parser.parse_args(argv)
    if not args.run_max: raise Stop('explicit_run_flag_required')
    verify_runtime(args.runtime)
    if digest(args.manifest) != MANIFEST_HASH: raise Stop('manifest_hash_changed')
    rows = validate_manifest(json.loads(args.manifest.read_text(encoding='utf-8')))
    # Import only the frozen runtime, never the working tool branch's src.
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(args.runtime.resolve() / 'src'))
    from max_logistics_collector import full_history as full
    from max_logistics_collector.history_probe import load_probe_config
    from max_logistics_collector.private_files import private_directory, check_private
    from max_logistics_collector.access import session_gate
    if Path(full.__file__).resolve().parents[2] != args.runtime.resolve(): raise Stop('wrong_import_root')
    out = args.output.resolve()
    for repo in (args.runtime.resolve(), Path(__file__).resolve().parents[1]):
        if out == repo or repo in out.parents: raise Stop('private_output_inside_repository')
    private_directory(out, exclusive=True); private_directory(out / 'diagnostics', exclusive=True)
    writer = Writer(out)
    info = json.loads((args.history / 'trial.json').read_text(encoding='utf-8'))
    browser = Path(info['browser_workspace'])
    config, contract, scope, offset = load_probe_config(browser)
    if scope.chat_id != info['chat_id'] or config['chat_title'] != info['chat_title'] or info['ui_offset'] != '+03:00':
        raise Stop('scope_changed')
    if any(tuple(r['key'][f] for f in ('source_system','identity_namespace','chat_id')) !=
           (scope.source_system, scope.identity_namespace, scope.chat_id) for r in rows):
        raise Stop('manifest_scope_changed')
    old_proof = json.loads((args.manifest.parent / 'source-unchanged-proof-private.json').read_text(encoding='utf-8'))
    source_paths = [Path(v['path']) for v in old_proof['after']]
    for path in (args.history / 'messages.sqlite3', args.manifest):
        if path.exists() and path not in source_paths: source_paths.append(path)
    before = [file_state(p) for p in source_paths]
    if before[:len(old_proof['after'])] != old_proof['after']: raise Stop('historical_sources_changed')
    writer.write('sources-before.json', before)
    shutil.copyfile(args.manifest, out / 'selected-21-private.json')
    tool_root = Path(__file__).resolve().parents[1]
    writer.write('provenance.json', dict(runtime_sha=RUNTIME, tool_sha=git(tool_root, 'rev-parse', 'HEAD'),
                 tool_file_sha256=digest(__file__), manifest_sha256=MANIFEST_HASH,
                 python=sys.version, playwright=importlib.metadata.version('playwright'),
                 mode='headed_read_only_profile_copy', real_max=True))
    contract = build_contract(contract)
    os.environ['PLAYWRIGHT_BROWSERS_PATH'] = str(args.browsers.resolve(strict=True))
    report = dict(status='admission', completed=[], partial=None)
    adapter = page = None
    start = None
    final_started = None
    failure = None
    # The original profile is not opened by Chromium. The gate prevents another collector using it while copied.
    try:
        from max_logistics_collector.message_lookup_time import saved_lookup_time, lookup_minute
        from types import SimpleNamespace
        for row in rows:
            lookup_minute(SimpleNamespace(offset=offset), saved_lookup_time(
                SimpleNamespace(**row['expected_saved_version']), confirmed_ui_offset=info['ui_offset']))
        with session_gate(profile_dir=browser, mode='maintenance', timeout=0):
            original_profile = browser / 'browser-profile'; check_private(original_profile)
            if any(p.is_symlink() or p.is_junction() for p in original_profile.rglob('*')):
                raise Stop('profile_links_forbidden')
            profile_before = [file_state(p) for p in sorted(original_profile.rglob('*')) if p.is_file()]
            private_directory(out / 'browser-profile', exclusive=True)
            shutil.copytree(original_profile, out / 'browser-profile', dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns('Singleton*','LOCK','lockfile'))
            check_private(out / 'browser-profile')
            if profile_before != [file_state(p) for p in sorted(original_profile.rglob('*')) if p.is_file()]:
                raise Stop('original_profile_changed_during_copy')
            writer.write('original-profile-before.json', profile_before)
        # Budget begins before the one and only browser launch, including startup.
        start = time.monotonic()
        writer.write('launch-once.json', dict(runtime_sha=RUNTIME, started_monotonic=start, phases_s=[180,720,60]))
        # Failed startup has no yielded page/cleanup hook. Conservatively account
        # for its entire startup+close interval, explicitly labeled below.
        final_started = start
        browser_yielded = False
        with full.browser_session(out / 'browser-profile', rows[0]['link'].replace('https://max.ru/','https://web.max.ru/'),
                                  deadline=start + PILOT_S, headless=False) as page:
            browser_yielded = True; final_started = None; diag = None
            try:
                diag = full.HistoryDiagnostics(out / 'diagnostics')
                diag.history_selector = contract.timeline; diag.menu_button = contract.menu_button
                adapter = full.HistoryAdapter(page,contract,scope,full.RequestedPeriod(info['requested_from'],info['requested_to']),
                    offset,expected_title=config['chat_title'],deadline=start+PILOT_S,scroll_limit=0,diagnostics=diag,
                    ui_zone='Europe/Moscow',recovery_enabled=True)
                adapter.card_limit=1000; adapter.navigation_budget_s=90
                full.require_authenticated(page)
                state=page.evaluate(full.EDITOR_JS,full.DEFAULT_SETTINGS)
                full.assert_empty(state,configured=bool(state['global_editor_count']))
                def read(row,cycle,deadline):
                    value=read_target(adapter,row,cycle,deadline,writer)
                    print(json.dumps(dict(label=row['label'],cycle=cycle,navigation_s=value['navigation_s'],reading_s=value['reading_s'])),flush=True)
                    return value
                report=sample(rows,read,writer,start=start)
            except BaseException as error:
                final_started=time.monotonic()
                try:
                    if (out/'report.json').exists():
                        report=json.loads((out/'report.json').read_text(encoding='utf-8'))
                    if diag is not None: diag.failure('sample',error,page=page)
                except BaseException as secondary:
                    error.add_note('failure_diagnostics_failed: '+str(secondary))
                raise
            finally:
                if final_started is None: final_started=time.monotonic()
    except BaseException as error:
        failure=error
        report.update(status='stopped',error_type=type(error).__name__,error=str(error),
                      error_notes=list(getattr(error,'__notes__',[])))
    finally:
        final_start=final_started or time.monotonic()
        try: report['browser_closed'] = page is None or page.is_closed()
        except Exception: report['browser_closed'] = False
        report['max_completed_readings']=22
        report['ui_operations']=getattr(adapter,'ui_operations',{})
        try:
            after=[file_state(p) for p in source_paths]
            profile_after=[file_state(p) for p in sorted(original_profile.rglob('*')) if p.is_file()] if 'profile_before' in locals() else None
            report['sources_unchanged']=after==before
            report['original_profile_unchanged']=profile_after==profile_before if 'profile_before' in locals() else None
            writer.write('sources-after.json',after)
            if not report['sources_unchanged'] or report['original_profile_unchanged'] is False:
                raise Stop('source_changed')
            verify_runtime(args.runtime)
            export_table(out,report)
        except BaseException as error:
            report.update(status='stopped',finalization_error=type(error).__name__+': '+str(error))
            if failure is not None: failure.add_note('finalization_failed: '+str(error))
            else: failure=error
        report['elapsed_s_before_final_report']=time.monotonic()-start if start is not None else None
        report['finalization_includes_failed_startup']=not locals().get('browser_yielded',False)
        if not report['browser_closed']:
            report['status']='stopped'
            failure=failure or Stop('browser_close_unconfirmed')
        completion=publish_final(writer,report,final_start)
        if completion['finalization_overrun']:
            failure=failure or Stop('finalization_budget_exhausted')
    print(json.dumps(dict(**completion,completed=len(report['completed']),output=str(out),
                          elapsed_s=time.monotonic()-start if start is not None else None,
                          error_type=type(failure).__name__ if failure else None)),flush=True)
    return 1 if failure else 0


if __name__ == '__main__':
    raise SystemExit(main())
