"""Strict projection for technical diagnostics at capture and export boundaries."""
from datetime import datetime
import math
from pathlib import PureWindowsPath

STAGES = frozenset("""
validation open_store backup start_run read verify_coverage save_messages summarize finish_run
close_store completed driver_start browser_launch page_create navigation readiness_wait
chat_selection checkpoint_return seek_latest period_reading supervisor author_enrichment
history_transition_wait browser_close driver_stop supervisor_admission supervisor_finalize supervisor_reap
""".split())
REASONS = frozenset("""
cancelled browser_call_stalled reading_not_advancing refresh_deadline diagnostic_timeout
copy_native_input_state_unconfirmed native_input_completion_unconfirmed native_input_evidence_unavailable
authorization_required browser_worker_interrupted browser_executable_missing copy_limit
time_limit scroll_limit unique_limit unknown_card history_item_gap window_overlap_missing
window_overlap_changed window_overlap_reordered window_overlap_ambiguous history_loading_not_finished
window_changed_during_reading unknown_history_item duplicate_identity_in_window message_order_unconfirmed
empty_history_without_identity_anchors message_time_changed_between_windows checkpoint_not_found_in_return_window
period_boundary_not_observed history_traversal_progress_unconfirmed target_chat_lost identity_card_not_visible card_read_target_unconfirmed
unsupported_quote_structure unsupported_media_structure unsupported_meta_structure unsupported_reactions_structure
unsupported_attachment_structure unrecognized_body_child invalid_request period_in_future
coverage_not_confirmed source_reported_read_errors operation_exception final_backup_failed unreadable_cards
completed stream_closed refresh_diagnostics_unavailable refresh_diagnostics_unconfirmed
browser_worker_not_reaped browser_worker_job_admission_failed result_io_admission_failed
""".split())
EXCEPTIONS = frozenset("""
RuntimeError ValueError TypeError KeyError AttributeError IndexError OverflowError AssertionError
OSError TimeoutError PermissionError FileNotFoundError FileExistsError ConnectionError
MemoryError SystemExit GeneratorExit Error TargetClosedError UIUnsafe UIExhausted UITargetLost
AuthRequired UIAuthenticationRequired StorageError ValidationError DiagnosticStop OperationalError
IntegrityError DatabaseError RefreshCancelled UIFieldUnavailable ExperimentError StorageBusyError
DatabaseNotFoundError UnsupportedSchemaError RunNotFoundError RunStateError ScopeMismatchError
IdempotencyConflictError UnsupportedObservationError StaleObservationError HistoryGap
""".split())
MODULES = frozenset("""
message_refresh refresh_process refresh_sources refresh_diagnostic observed_history diagnostic_result_io
diagnostic_trace chat_navigation ui_recovery dom_adapter history_probe desktop_workspace
collection_workflow backup backup_catalog managed storage store models observe
""".split())


def enum(value, choices):
    return value if isinstance(value, str) and value in choices else None


def natural(value, *, signed=False):
    return value if type(value) is int and (-2**32 if signed else 0) <= value < 2**40 else None


def exception_record(error):
    frames = []
    tb = error.__traceback__
    while tb is not None:
        module = tb.tb_frame.f_globals.get('__name__')
        basename = PureWindowsPath(tb.tb_frame.f_code.co_filename).stem
        if (isinstance(module, str) and module.startswith('max_logistics_collector.')
                and basename in MODULES):
            frames.append({'module': basename, 'line': tb.tb_lineno})
        else:
            frames.append({'module': 'external', 'line': tb.tb_lineno})
        tb = tb.tb_next
    return safe_exception({'type': type(error).__name__, 'frames': frames[-12:],
                           'omitted_frames': max(0, len(frames)-12)})


def safe_exception(value, absent='exception_not_reported'):
    value = value if isinstance(value, dict) else {}
    kind = enum(value.get('type'), EXCEPTIONS)
    frames = []
    items = value.get('frames')
    if isinstance(items, list):
        for frame in items[-12:]:
            if isinstance(frame, dict):
                module = enum(frame.get('module'), MODULES | {'external'})
                line = natural(frame.get('line'))
                if module is not None and line is not None:
                    frames.append({'module': module, 'line': line})
    known_type_gap = enum(value.get('type_unavailable'),
                          {'exception_type_not_allowlisted', 'exception_not_reported', 'no_exception_for_outcome',
                           'worker_no_exception_packet', 'legacy_record'})
    return {'type': kind, 'frames': frames,
            'omitted_frames': (natural(value.get('omitted_frames')) or 0)
            + (max(0, len(items)-12) if isinstance(items, list) else 0),
            'type_unavailable': None if kind else known_type_gap or (
                'exception_type_not_allowlisted' if 'type' in value and value['type'] is not None else absent),
            'traceback_unavailable': None if frames else 'no_safe_frames_received'}


def instant(value):
    if not isinstance(value, str) or len(value) > 40:
        return None
    try:
        date = datetime.fromisoformat(value)
        return date.isoformat() if date.utcoffset() is not None else None
    except (ValueError, OverflowError):
        return None


def interval(value):
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        return None
    a, b = map(instant, value)
    if a and b and datetime.fromisoformat(a) < datetime.fromisoformat(b):
        return [a, b]
    return None


def duration(value):
    return round(float(value),3) if type(value) in (int,float) and math.isfinite(value) and 0<=value<7*24*3600 else None


def safe_attempt(value):
    stage = enum(value.get('stage'), STAGES)
    reason = enum(value.get('reason'), REASONS | EXCEPTIONS)
    item = {'stage': stage, 'stage_unavailable': None if stage else 'worker_phase_not_received',
            'reason': reason, 'reason_unavailable': None if reason else 'worker_reason_not_allowlisted',
            'recovery_scheduled': value.get('recovery_scheduled') is True,
            'worker_reaped': value.get('worker_reaped') is True,
            'exception': safe_exception(value.get('exception'), 'worker_no_exception_packet')}
    item['elapsed_s']=duration(value.get('elapsed_s'))
    item['elapsed_s_unavailable']=None if item['elapsed_s'] is not None else 'not_recorded'
    for key in ('number', 'checkpoint_before', 'checkpoint_after',
                'committed_observations', 'traversed', 'worker_exitcode', 'telemetry_gaps'):
        item[key] = natural(value.get(key), signed=key == 'worker_exitcode')
    return item


def project(value, result):
    legacy = 'diagnostic_version' not in value
    missing = 'legacy_record' if legacy else 'not_recorded'
    result['diagnostic_version'] = 3
    bounds = interval(value.get('requested_period'))
    result['requested_period'] = bounds
    zone = value.get('requested_timezone')
    # Time zone names and offsets are static in the manual collection UI.
    result['requested_timezone'] = enum(zone, {'Europe/Moscow', 'UTC'})
    raw_bounds = value.get('confirmed_bounds')
    checked = [pair for entry in raw_bounds[:64] if (pair := interval(entry))] if isinstance(raw_bounds, list) else []
    result['confirmed_bounds'] = checked
    count = result['checked_intervals']
    result['confirmed_bounds_unavailable'] = (missing if not isinstance(raw_bounds, list) else 'bounds_omitted'
                                               if len(checked) != count else None)
    result['requested_period_unavailable'] = None if bounds else missing
    result['requested_timezone_unavailable'] = None if result['requested_timezone'] else missing
    attempts = value.get('attempts')
    attempts = [safe_attempt(row) for row in attempts[-16:] if isinstance(row, dict)] if isinstance(attempts, list) else []
    result['attempts'] = attempts
    attempt_count = natural(value.get('attempt_count'))
    result['attempt_count'] = attempt_count
    result['attempts_omitted'] = None if attempt_count is None else max(0, attempt_count-len(attempts))
    result['attempts_unavailable'] = None if attempts else (
        'no_supervisor_attempt_reached' if attempt_count == 0 else missing)
    result['stop_stage'] = enum(value.get('stop_stage'), STAGES)
    result['stop_stage_unavailable'] = None if result['stop_stage'] else missing
    result['stop_reason'] = enum(value.get('stop_reason'), REASONS | EXCEPTIONS)
    result['stop_reason_unavailable'] = None if result['stop_reason'] else (
        'no_stop_on_success' if value.get('status') == 'success' else
        'reason_not_allowlisted' if value.get('stop_reason') is not None else missing)
    result['exception'] = safe_exception(value.get('exception'),
                                         'legacy_record' if legacy else 'no_exception_for_outcome')
    # A projected legacy record is projected again when read. Retain the
    # provenance of absent fields without accepting arbitrary explanations.
    for key in ('confirmed_bounds', 'requested_period', 'requested_timezone',
                'attempts', 'stop_stage', 'stop_reason'):
        field = key+'_unavailable'
        if value.get(field) in ('legacy_record','not_recorded') and (
                result[field] is not None or key == 'confirmed_bounds' and not checked):
            result[field] = value[field]
    if not result['stop_reason'] and value.get('stop_reason_unavailable') == 'reason_not_allowlisted':
        result['stop_reason_unavailable'] = 'reason_not_allowlisted'
    return result


def failure_context(result, attempts):
    """Same final worker phase for UI and export, only for its matching read stop.

    A later save/finish/backup failure takes precedence over an earlier worker.
    No arbitrary browser text or unknown phase becomes a user-facing reason.
    """
    final = attempts[-1] if attempts else {}
    if result.stop_stage == 'read' and final.get('reason') == result.stop_reason:
        stage = enum(final.get('stage'), STAGES) or 'supervisor'
        error = result.exception or final.get('exception') or {'type_unavailable': 'worker_no_exception_packet'}
        return stage, safe_exception(error)
    return result.stop_stage, result.exception
