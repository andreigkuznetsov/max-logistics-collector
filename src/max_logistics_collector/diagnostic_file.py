"""Capture only path metrics for diagnostic I/O, never a path or payload."""
from contextlib import contextmanager
from pathlib import Path
import stat


def path_metrics(path, sample):
    value = str(path)
    extended = value.startswith('\\\\?\\')
    try:
        directory = stat.S_ISDIR(path.parent.stat().st_mode)
    except FileNotFoundError:
        directory = False
    except OSError:
        directory = None
    return {
        'path_utf16': len(value.encode('utf-16-le', errors='surrogatepass')) // 2,
        'extended_prefix': extended,
        'parent_is_directory': directory,
        'parent_sample': sample,
    }


def annotate(error, metrics):
    if not hasattr(error, 'diagnostic_file'):
        error.diagnostic_file = dict(metrics, errno=error.errno, winerror=getattr(error, 'winerror', None))


def observe_failed_open(error, directory):
    """Fallback for diagnostic helpers that record their path only on failure."""
    filename = getattr(error, 'filename', None)
    if isinstance(error, OSError) and not hasattr(error, 'diagnostic_file') and isinstance(filename, str):
        path = Path(filename)
        if path.parent == directory:
            annotate(error, path_metrics(path, 'after_error'))


@contextmanager
def diagnostic_output(path, mode):
    metrics = path_metrics(path, 'before_open')
    try:
        with path.open(mode, encoding='utf-8') as stream:
            yield stream
    except OSError as error:
        annotate(error, metrics)
        raise


def original_error(error):
    return getattr(error, 'diagnostic_primary', error)


def has_diagnostic_failure(error):
    error = original_error(error)
    return bool(getattr(error, 'diagnostic_failures', ()) or hasattr(error, 'diagnostic_file'))


def diagnostic_stop(code, primary, secondary):
    # Preserve the existing unsafe stop when proof could not be persisted.
    # The support report still identifies the original operation failure.
    from .ui_recovery import UIUnsafe
    error = UIUnsafe(code)
    if primary is not None:
        error.diagnostic_primary = original_error(primary)
    remember_diagnostic_failure(error, secondary)
    return error


def remember_diagnostic_failure(primary, secondary):
    primary = original_error(primary)
    if primary is secondary:
        return
    errors = getattr(primary, 'diagnostic_failures', ())
    if len(errors) < 2:
        primary.diagnostic_failures = (*errors, secondary)
