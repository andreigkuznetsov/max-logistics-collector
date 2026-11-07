"""E1 only: explicit disposable setup and two passes; never imported by the CLI."""

import argparse
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass
import json
import os
from pathlib import Path
import sys

from .access import AccessBusyError, session_gate
from .managed import bootstrap_store, managed_open
from .storage import RequestedPeriod, RunScope, StorageError, open_store


class ExperimentError(Exception):
    """Intentionally contains only a fixed diagnostic code, never source data."""


@dataclass(frozen=True)
class ExperimentResult:
    run_ids: tuple[int, int]
    first_count: int
    second_count: int
    common_count: int
    second_results: dict[str, int]


def prepare(database, profile, *, browser_profile=None):
    """New paths only. Each phase closes SQLite before giving up its gate."""
    database, profile = Path(database).resolve(), Path(profile).resolve()
    browser = Path(browser_profile).resolve() if browser_profile else profile / 'browser-profile-e1'
    if profile.exists() or database.exists() or database.is_symlink() or browser.exists():
        raise ExperimentError('new_paths_required')
    if (database == profile or database.is_relative_to(browser) or profile.is_relative_to(browser)):
        raise ExperimentError('overlapping_paths')
    with session_gate(profile_dir=profile, mode='maintenance'):
        if database.exists() or any(p.name != 'access.lock' for p in profile.iterdir()):
            raise ExperimentError('new_paths_required')
        database.parent.mkdir(parents=True, exist_ok=True)
        # create=True also accepts existing supported/empty files. Reserve the
        # fresh name atomically first, so a file appearing after exists() is
        # rejected instead of adopted. Keep the handle through initialization.
        with database.open('xb'):
            with open_store(database, create=True):
                pass
        browser.mkdir(parents=True)
        # An interrupted setup is deliberately not resumed or overwritten.
        with (profile / 'e1-profile.json').open('x', encoding='utf-8') as stream:
            json.dump({'format': 1, 'purpose': 'disposable-e1', 'browser_profile': str(browser)}, stream)
            stream.flush()
            os.fsync(stream.fileno())
    # bootstrap owns its own gate; there is no open SQLite connection in this gap.
    return bootstrap_store(database, profile_dir=profile).storage_id


def browser_path(profile):
    """Only the fresh child created by prepare; no arbitrary Chrome profile path."""
    profile = Path(profile).resolve()
    marker = json.loads((profile / 'e1-profile.json').read_text(encoding='utf-8'))
    if (not isinstance(marker, dict) or set(marker) != {'format', 'purpose', 'browser_profile'}
            or type(marker['format']) is not int or marker['format'] != 1
            or marker['purpose'] != 'disposable-e1' or not isinstance(marker['browser_profile'], str)):
        raise ExperimentError('not_an_e1_profile')
    path = Path(marker['browser_profile'])
    if (not path.is_absolute() or not path.is_dir()
            or path.is_symlink() or path.resolve() != path):
        raise ExperimentError('not_an_e1_profile')
    return path


def _verify_pass(store, run_id, inputs, results, before):
    observations = store.list_run_observations(run_id)
    if len(observations) != len(inputs):
        raise ExperimentError('observation_count_mismatch')
    for source, result, observation in zip(inputs, results, observations, strict=True):
        message = store.get_message(source.key)
        versions = store.list_versions(source.key)
        old = before[source.key]
        expected_added = 0 if result.result == 'no_change' else 1
        if (not message or len(versions) != len(old) + expected_added
                or versions[:len(old)] != old
                or message.id != result.message_id
                or message.current_version.revision != result.effective_revision
                or observation.id != result.observation_id
                or observation.message_id != message.id
                or observation.source_message_id != source.key.source_message_id
                or observation.result != result.result
                or observation.effective_revision != result.effective_revision
                or observation.payload != json.loads(source.payload())
                or observation.observed_at != source.observed_at):
            raise ExperimentError('public_verification_failed')


def collect_two_passes(store, adapter, scope, period, *, allow_empty=False,
                       require_common=True, run_started=None):
    """Public Store operations only. Storage failures cause no additional writes."""
    runs, passes, counts = [], [], []
    for number in (1, 2):
        run = store.start_run(scope, 'browser', period)
        runs.append(run)
        inputs, results, before = [], [], {}
        try:
            if run_started is not None:
                run_started(run)
            for source in adapter.read_pass(number):
                if (source.key.source_system, source.key.identity_namespace, source.key.chat_id) != (
                    scope.source_system, scope.identity_namespace, scope.chat_id
                ):
                    raise ExperimentError('wrong_chat')
                if source.key in before:
                    raise ExperimentError('duplicate_in_pass')
                before[source.key] = store.list_versions(source.key)
                result = store.observe(run, f'e1-{len(inputs) + 1}', source)
                inputs.append(source)
                results.append(result)
            if not inputs and not allow_empty:
                raise ExperimentError('empty_pass')
            _verify_pass(store, run, inputs, results, before)
            store.finish_run(run, 'succeeded', coverage_status='unknown')
        except StorageError:
            # Do not try to finish/recover a run after an uncertain storage result.
            raise
        except BaseException as original:
            try:
                store.finish_run(run, 'failed', coverage_status='unknown', error_code='e1_source_or_check')
            except BaseException as cleanup:
                raise BaseExceptionGroup('E1 failure and run completion failed', [original, cleanup]) from None
            raise
        passes.append({source.key for source in inputs})
        counts.append(dict(Counter(r.result for r in results)))
    common = passes[0] & passes[1]
    if not common and require_common:
        raise ExperimentError('no_common_messages')
    return ExperimentResult(tuple(runs), len(passes[0]), len(passes[1]), len(common), counts[1])


def run_experiment(storage_id, profile, adapter_factory, scope, period):
    """One invocation only per disposable profile, including after a crash."""
    profile = Path(profile)
    with managed_open(storage_id, profile_dir=profile) as store:
        browser_path(profile)
        marker = profile / 'e1-attempt.json'
        if marker.exists() or marker.is_symlink():
            raise FileExistsError('E1 already attempted')
        with adapter_factory() as adapter:
            adapter.preflight()  # Confirm selected chat before the first start_run.
            with marker.open('x', encoding='utf-8') as stream:
                json.dump({'format': 1, 'state': 'started-no-resume'}, stream)
                stream.flush()
                os.fsync(stream.fileno())
            result = collect_two_passes(store, adapter, scope, period)
        all_keys = adapter.keys
        saved = {key: (store.get_message(key), store.list_versions(key)) for key in all_keys}
        run_records = {run: store.get_run(run) for run in result.run_ids}
        saved_observations = {run: store.list_run_observations(run) for run in result.run_ids}
    # Close/reopen is intentional; every open acquires and validates the same gate.
    with managed_open(storage_id, profile_dir=profile) as store:
        if (saved != {key: (store.get_message(key), store.list_versions(key)) for key in all_keys}
                or run_records != {run: store.get_run(run) for run in result.run_ids}
                or saved_observations != {run: store.list_run_observations(run) for run in result.run_ids}):
            raise ExperimentError('reopen_verification_failed')
    return result  # Only after both managed contexts have closed successfully.


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse's original message can interpolate sensitive argument values.
        self.exit(2, 'Некорректные параметры E1. Используйте --help.\n')


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8')
    parser = _Parser(description='E1: разовый тест Playwright → SQLite; два прохода, без восстановления.',
                     prog='python -m max_logistics_collector.experiment', allow_abbrev=False, color=False)
    sub = parser.add_subparsers(dest='command', required=True)
    prep = sub.add_parser('prepare', help='создать новое тестовое хранилище')
    prep.add_argument('--database', required=True)
    prep.add_argument('--profile', required=True)
    prep.add_argument('--browser-profile', help='новый отдельный каталог браузера')
    for command in ('login', 'run'):
        p = sub.add_parser(command, help='отдельный вход' if command == 'login' else 'два ручных прохода')
        p.add_argument('--storage-id', required=True)
        p.add_argument('--profile', required=True)
        p.add_argument('--browsers', required=True)
        p.add_argument('--chat-url', required=True)
        if command == 'run':
            p.add_argument('--chat-id', required=True)
            p.add_argument('--chat-title', required=True)
            p.add_argument('--from', dest='start', required=True)
            p.add_argument('--to', dest='end', required=True)
            p.add_argument('--ui-offset', required=True)
            p.add_argument('--dom-contract', required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == 'prepare':
            print(json.dumps({'storage_id': prepare(args.database, args.profile,
                                                   browser_profile=args.browser_profile)}))
            return 0
        from .max_browser import BrowserAdapter, browser_session, load_contract, parse_offset, validate_chat_url
        validate_chat_url(args.chat_url)
        if os.environ.get('DEBUG') or os.environ.get('PWDEBUG'):
            raise ExperimentError('debug_logging_forbidden')
        os.environ['PLAYWRIGHT_BROWSERS_PATH'] = str(Path(args.browsers).resolve(strict=True))
        if args.command == 'login':
            with managed_open(args.storage_id, profile_dir=args.profile):
                with browser_session(browser_path(args.profile), args.chat_url):
                    input('Войдите сами в отдельном окне. После входа нажмите Enter здесь. ')
            print('{"code":"login_window_closed"}')
            return 0
        period = RequestedPeriod(args.start, args.end)
        if any(t.second or t.microsecond for t in (period.requested_from, period.requested_to)):
            raise ExperimentError('minute_aligned_period_required')
        offset = parse_offset(args.ui_offset)
        contract = load_contract(args.dom_contract)
        scope = RunScope('max', 'max_link', args.chat_id)
        @contextmanager
        def factory():
            with browser_session(browser_path(args.profile), args.chat_url) as page:
                yield BrowserAdapter(page, contract, scope, period, offset, expected_title=args.chat_title)
        result = run_experiment(args.storage_id, args.profile, factory, scope, period)
        print(json.dumps({'code': 'two_passes_verified', 'runs': result.run_ids,
                          'first_count': result.first_count, 'second_count': result.second_count,
                          'common_count': result.common_count, 'second_results': result.second_results}))
        return 0
    except AccessBusyError:
        print('{"code":"e1_busy"}', file=sys.stderr)
        return 3
    except KeyboardInterrupt:
        print('{"code":"cancelled_no_resume"}', file=sys.stderr)
        return 130
    except BaseException:
        # Never stringify a browser/storage exception: it may contain URL or DOM text.
        print('{"code":"e1_stopped_preserve_files"}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
