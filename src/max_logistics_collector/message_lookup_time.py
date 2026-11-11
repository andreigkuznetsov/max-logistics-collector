"""Saved local message time as a candidate filter, never message identity."""
from datetime import datetime,tzinfo
from .storage import MessageTimeReading
from .max_browser import parse_offset
from .ui_recovery import UIExhausted,UIFieldUnavailable


def saved_lookup_time(version,*,confirmed_ui_offset=None):
    """Use an explicit stored offset or the caller's confirmed ORIGINAL UI context.

    The latter must come from the saved dataset context, not a guessed current
    screen. This transient reading never changes the Store time/zone/history.
    Missing provenance stays unknown and is rejected by lookup_minute.
    """
    if version.message_time_raw is None:return None
    return MessageTimeReading(version.message_time_raw,version.message_time_value,
        version.message_time_precision,
        (version.message_time_zone or confirmed_ui_offset)
        if version.message_time_precision in ('minute','second') else None)


def lookup_minute(adapter,reading):
    try:
        if not isinstance(reading,MessageTimeReading) or reading.precision not in ('minute','second') or reading.zone is None:
            raise ValueError('saved_minute_and_source_offset_required')
        ui_offset=getattr(adapter,'offset',None)
        if not isinstance(ui_offset,tzinfo) or ui_offset.utcoffset(None) is None:
            raise ValueError('confirmed_ui_offset_required')
        source=datetime.fromisoformat(reading.value).replace(tzinfo=parse_offset(reading.zone))
        return source.astimezone(ui_offset).replace(tzinfo=None,second=0,microsecond=0)
    except (ValueError,TypeError) as error:
        raise UIExhausted('message_lookup',0,UIFieldUnavailable(str(error))) from error
