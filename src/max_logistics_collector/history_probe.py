"""Bounded read-only history diagnostics; no Store, runs or coverage decisions."""
from dataclasses import replace
import json
import os
from pathlib import Path
import time
from uuid import uuid4

from .access import session_gate
from .experiment import ExperimentError, _Parser
from .max_browser import BrowserAdapter, browser_session, load_contract, parse_offset, validate_chat_url
from .private_files import private_directory, check_private
from .storage import RunScope


def _outside(path):
    path = Path(path).absolute()
    if not path.is_absolute() or any(p.lower() == 'attempt-01' for p in path.parts):
        raise ExperimentError('probe_workspace_required')
    for parent in (path, *path.parents):
        if parent.is_symlink() or parent.is_junction() or (parent / '.git').exists():
            raise ExperimentError('probe_workspace_required')
    return path


def prepare(workspace):
    root = _outside(workspace)
    # A new, independent workspace only. Never adopts an existing browser profile.
    private_directory(root, exclusive=True)
    private_directory(root / 'browser-profile', exclusive=True)
    private_directory(root / 'reports', exclusive=True)
    (root / 'probe-workspace.json').write_text('{"format":1,"purpose":"history-probe"}', encoding='utf-8')


def workspace_path(workspace):
    root = _outside(workspace)
    for child in (root, root / 'browser-profile', root / 'reports'):
        check_private(child)
    marker = root / 'probe-workspace.json'
    if marker.is_symlink() or marker.is_junction() or json.loads(marker.read_text(encoding='utf-8')) != {
            'format': 1, 'purpose': 'history-probe'}:
        raise ExperimentError('probe_workspace_required')
    return root


def _loading_check(samples):
    """A same-channel UI-candidate cycle, not proof of a history/network request."""
    fields = ('busy', 'progress_layout_boxes', 'loading_layout_boxes')
    eligible = [key for key in fields if samples[0][key] is not None and not samples[0][key]]
    started = [key for key in eligible if any(sample[key] for sample in samples[1:])]
    completed = [key for key in started if not samples[-1][key]]
    if len(completed) < len(started):
        result, reason = 'not_checked', 'candidate_still_active'
    elif completed:
        result, reason = 'ui_candidate_cycle_observed', 'same_channel_start_and_return_to_baseline'
    else:
        result, reason = 'not_checked', 'no_candidate_cycle_observed'
    return {'result': result, 'reason': reason, 'started_channels': started,
            'completed_channels': completed, 'phase': 'before_identity_copy',
            'meaning': 'ui_candidates_only_not_causal_history_request_or_exhaustion'}


def probe(adapter, *, loading=None, end=None, budget_s=60, wait_ms=2000,
          copy_ms=1500, clock=time.monotonic, deadline=None, save=lambda report: None):
    """One nearby loaded-DOM edge attempt and bounded coordinate return; sampled IDs.

    Signals are observations, never proof of loading completion or exhaustion.
    save receives only pseudonyms/counts/flags/codes, including on failure.
    """
    if not 0 < budget_s <= 60 or not 0 < wait_ms <= 2000 or not 100 <= copy_ms <= 1500:
        raise ExperimentError('invalid_probe_limits')
    started = clock()
    deadline = min(deadline, started + budget_s) if deadline is not None else started + budget_s
    report = {'format': 1, 'kind': 'history_probe', 'windows': [], 'transitions': [],
              'stop': 'in_progress', 'claims': 'observations_only_no_coverage',
              'signal_semantics': 'layout_boxes_not_visibility', 'command_outcome': 'not_completed',
              'sampling': {'selection': 'up_to_three_visible_cards_in_dom_order',
                           'overlap_claim': 'shared_sampled_messages_only',
                           'full_window_continuity': 'not_assessed'},
              'limitations': ['initial_copy_can_trigger_delayed_loading',
                              'ui_cycle_does_not_prove_cause_or_request',
                              'sample_overlap_not_continuity'],
              'loading_check': {'result': 'not_checked', 'reason': 'edge_not_attempted'},
              'limits': {'budget_s': budget_s, 'transitions': 2, 'anchors_per_window': 3,
                         'wait_ms': wait_ms, 'copy_ms': copy_ms, 'max_distance_viewports': 1}}
    identities = {}
    original = adapter.contract

    def remaining():
        left = int((deadline - clock()) * 1000)
        if left < 100:
            raise ExperimentError('probe_deadline')
        adapter.page.set_default_timeout(min(left, 1500))
        return left

    def signals():
        remaining()
        # No text, attributes other than explicit aria-busy, URLs or HTML returned.
        return adapter._timeline().evaluate('''(root, selectors) => {
            const boxes = selector => selector === null ? null :
                [...root.querySelectorAll(selector)].filter(n => n.getClientRects().length > 0).length;
            return {busy: root.getAttribute('aria-busy') === 'true',
                progress_layout_boxes: boxes('[role="progressbar"]'),
                loading_layout_boxes: boxes(selectors.loading),
                end_candidate_layout_boxes: boxes(selectors.end),
                cards: root.querySelectorAll(selectors.message).length};
        }''', {'loading': loading, 'end': end, 'message': original.message})

    def window():
        report['stage'] = 'sample'
        remaining()
        timeline = adapter._timeline()
        before = signals()
        nodes = timeline.locator(original.message).element_handles()
        anchors = []
        positions = []
        try:
            if len(nodes) > 100:
                raise ExperimentError('probe_card_limit')
            for node in nodes:
                remaining()
                # Only currently visible cards; never seek a different card if copying fails.
                visible = node.evaluate('''(n, selector) => {
                    const r=n.getBoundingClientRect();
                    const root=n.closest(selector).getBoundingClientRect();
                    return n.isConnected && r.width>0 && r.height>0 &&
                        r.bottom>Math.max(0,root.top) && r.top<Math.min(innerHeight,root.bottom);
                }''', original.timeline)
                if not visible:
                    continue
                before_position = node.evaluate('n => ({top:n.getBoundingClientRect().top})')
                adapter.contract = replace(original, timeout_ms=min(copy_ms, remaining()))
                key = adapter._copy_key(node)  # Existing nonce/full-chat/identity/hover checks.
                if key not in identities:
                    identities[key] = 'p' + str(len(identities) + 1)
                if identities[key] in anchors:
                    raise ExperimentError('probe_duplicate_anchor')
                anchors.append(identities[key])
                positions.append(node.evaluate('(n, before) => n.getBoundingClientRect().top !== before.top', before_position))
                if len(anchors) == 3:
                    break
        finally:
            adapter.contract = original
            for node in nodes:
                node.dispose()
        if not anchors:
            raise ExperimentError('probe_no_visible_anchor')
        result = {'anchors': anchors, 'before': before, 'after': signals(),
                  'sample_only': True, 'copy_shifted_card': positions}
        report['windows'].append(result)
        save(report)
        return set(anchors)

    try:
        report['stage'] = 'preflight'
        save(report)
        remaining()
        # E1 preflight deliberately selects the first card. Do not let that
        # selection seek a distant off-screen card merely for this diagnostic.
        first = adapter._timeline().locator(original.message).first
        if not first.count() or not first.evaluate('''(n, selector) => {
            const r=n.getBoundingClientRect(), t=n.closest(selector).getBoundingClientRect();
            return r.height>0 && r.width>0 && r.top>=Math.max(0,t.top) && r.bottom<=Math.min(innerHeight,t.bottom);
        }''', original.timeline):
            raise ExperimentError('probe_first_card_outside_window')
        report['preflight_signals'] = [signals()]
        adapter.contract = replace(original, timeout_ms=min(copy_ms, remaining()))
        adapter.preflight()  # Same selected chat title and freshly copied full chat ID.
        adapter.contract = original
        report['preflight_signals'].append(signals())
        previous = window()
        seen = set(previous)
        remaining()
        origin = adapter._timeline().evaluate('n => n.scrollTop')
        for direction in (-1, 1):
            report['stage'] = 'older_transition' if direction < 0 else 'return_transition'
            remaining()
            transition = {'direction': 'older' if direction < 0 else 'return',
                          'signals': [], 'overlap': [], 'new': [], 'motion': None}
            report['transitions'].append(transition)
            transition['signals'].append(signals())
            remaining()
            # Reach only the nearby loaded-DOM edge (the E1 scroll mechanism).
            # Never seek a distant edge or repeat to consume history.
            transition['motion'] = adapter._timeline().evaluate('''(n, target) => {
                const before=n.scrollTop;
                const height=n.clientHeight, distance=Math.abs(before-target);
                if (before<0 || height<=0 || distance>height)
                    return {allowed:false,moved:false,before,target,height,distance};
                n.scrollTop=target;
                return {allowed:true,moved:n.scrollTop!==before,before,target,height,distance,
                        after:n.scrollTop,at_container_top:n.scrollTop===0};
            }''', 0 if direction < 0 else origin)
            motion = transition['motion']
            if not motion['allowed'] or (direction < 0 and not motion['moved']):
                reason = ('edge_outside_local_budget' if direction < 0 else 'return_outside_local_budget')
                if motion['allowed']:
                    reason = 'already_at_container_top_no_movement'
                transition['conclusion'] = 'not_checked'
                transition['reason'] = reason
                if direction < 0:
                    report['loading_check'] = {'result': 'not_checked', 'reason': reason}
                report['stop'] = 'bounded_scenario_not_checked'
                return report
            if direction < 0:
                report['loading_check'] = {'result': 'not_checked', 'reason': 'edge_attempt_incomplete'}
            until = min(deadline, clock() + wait_ms / 1000)
            while clock() < until:
                remaining()
                transition['signals'].append(signals())
                adapter.page.wait_for_timeout(min(100, max(1, (until-clock())*1000)))
            if direction < 0:
                report['loading_check'] = _loading_check(transition['signals'])
                transition['loading_check'] = report['loading_check']
            current = window()
            transition['overlap'] = sorted(previous & current)
            transition['new'] = sorted(current - previous)
            transition['new_in_probe'] = sorted(current - seen)
            transition['progress'] = bool(current - seen)
            # Silence, no movement, repeated anchors and end candidates are NOT history end.
            transition['conclusion'] = 'new_sampled_ids' if current - seen else 'no_progress_observed'
            seen.update(current)
            previous = current
            save(report)
        report['stop'] = 'bounded_scenario_finished'
        report['stage'] = 'finished'
    except BaseException as error:
        # Do not copy exception messages/call logs: they can contain private URLs/DOM.
        codes = {'probe_deadline', 'probe_duplicate_anchor', 'probe_first_card_outside_window', 'probe_no_visible_anchor', 'probe_card_limit', 'message_target_lost',
                 'message_target_not_unique', 'copy_menu_open_result_uncertain',
                 'link_identity_mismatch', 'selected_chat_title_mismatch',
                 'no_fresh_link', 'menu_rerender_limit'}
        report['stop'] = str(error) if isinstance(error, ExperimentError) and str(error) in codes else 'probe_stopped'
        report['error_type'] = type(error).__name__ if type(error).__module__.startswith(('builtins', 'playwright.', 'max_logistics_collector.')) else 'Error'
        raise
    finally:
        adapter.contract = original
        report['elapsed_ms'] = max(0, int((clock() - started) * 1000))
        save(report)
    return report


def main(argv=None):
    parser = _Parser(description='Read-only two-window history diagnostic; no Store or coverage.',
                     allow_abbrev=False, color=False)
    parser.add_argument('command', choices=('prepare', 'login', 'probe'))
    parser.add_argument('--workspace', required=True)
    parser.add_argument('--browsers')
    args = parser.parse_args(argv)
    try:
        if args.command == 'prepare':
            prepare(args.workspace)
            print('{"code":"probe_workspace_prepared"}')
            return 0
        root = workspace_path(args.workspace)
        if os.environ.get('DEBUG') or os.environ.get('PWDEBUG'):
            raise ExperimentError('debug_logging_forbidden')
        check_private(root / 'config.json')
        config = json.loads((root / 'config.json').read_text(encoding='utf-8'))
        required = {'chat_url', 'chat_id', 'chat_title', 'dom_contract', 'ui_offset'}
        if not isinstance(config, dict) or not required <= config.keys() or config.keys() - required - {'loading', 'end'}:
            raise ExperimentError('invalid_probe_config')
        if any(not isinstance(config[k], str) or not config[k].strip() for k in required):
            raise ExperimentError('invalid_probe_config')
        if any(config.get(k) is not None and (not isinstance(config[k], str) or not config[k].strip())
               for k in ('loading', 'end')):
            raise ExperimentError('invalid_probe_config')
        url = validate_chat_url(config['chat_url'])
        if Path(config['dom_contract']).absolute() != root / 'dom-contract.json':
            raise ExperimentError('workspace_contract_required')
        check_private(root / 'dom-contract.json')
        contract = load_contract(config['dom_contract'])
        scope = RunScope('max', 'max_link', config['chat_id'])
        offset = parse_offset(config['ui_offset'])
        os.environ['PLAYWRIGHT_BROWSERS_PATH'] = str(Path(args.browsers).resolve(strict=True))
        with session_gate(profile_dir=root, mode='maintenance'):
            if args.command == 'login':
                # Separate manual authentication, no diagnostics or trace during password/2FA.
                with browser_session(root / 'browser-profile', url):
                    input('Войдите вручную. После завершения нажмите Enter: ')
            else:
                report_dir = root / 'reports' / str(uuid4())
                private_directory(report_dir, exclusive=True)
                deadline = time.monotonic() + 60
                def save(report):
                    pending = report_dir / 'report.pending'
                    with pending.open('w', encoding='utf-8') as stream:
                        stream.write(json.dumps(report, ensure_ascii=True, indent=2))
                        stream.flush()
                        os.fsync(stream.fileno())
                    os.replace(pending, report_dir / 'report.json')
                # A failed navigation also leaves a fixed, non-sensitive stage indication.
                save({'format': 1, 'stop': 'browser_open_not_completed', 'stage': 'navigation'})
                result = None
                try:
                    with browser_session(root / 'browser-profile', url, deadline=deadline) as page:
                        adapter = BrowserAdapter(page, contract, scope, None, offset,
                                                 expected_title=config['chat_title'])
                        result = probe(adapter, loading=config.get('loading'), end=config.get('end'), deadline=deadline, save=save)
                except BaseException:
                    if result is not None:
                        result['command_outcome'] = 'browser_cleanup_failed'
                        save(result)
                    raise
                result['command_outcome'] = 'browser_closed'
                save(result)
        if args.command == 'probe':
            code = ('probe_not_checked' if result['loading_check']['result'] == 'not_checked'
                    else 'probe_ui_candidate_cycle_observed')
            print(json.dumps({'code': code}))
        else:
            print('{"code":"probe_login_closed"}')
        return 0
    except KeyboardInterrupt:
        print('{"code":"probe_cancelled"}')
        return 130
    except BaseException:
        print('{"code":"probe_stopped_preserve_files"}')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
