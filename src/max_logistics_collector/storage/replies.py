"""Reply evidence is independent of message text versions; all SQL stays in Store."""
from dataclasses import dataclass
from datetime import datetime
import json
import re
from .observations import MessageKey
from .models import _utc,_utc_text,_nonempty
from .errors import ValidationError,RunStateError,ScopeMismatchError,IdempotencyConflictError,StaleObservationError,StorageError

METHODS={'confirmed':'native_quote_highlight_fresh_link_v1','no_quote_checked':'confirmed_card_quote_absence_v1','failed':'reply_link_attempt_v1'}

@dataclass(frozen=True)
class ReplyReading:
    key: MessageKey
    observed_at: datetime | str
    state: str
    source: MessageKey | None = None
    reason: str | None = None
    source_sha: str | None = None

    def __post_init__(self):
        if not isinstance(self.key,MessageKey) or not isinstance(self.state,str) or self.state not in METHODS:raise ValidationError('Invalid reply reading')
        object.__setattr__(self,'observed_at',_utc(self.observed_at))
        if self.state=='confirmed':
            if not isinstance(self.source,MessageKey) or self.source==self.key:raise ValidationError('Distinct full source key required')
            if self.reason is not None:raise ValidationError('Confirmed reading cannot have failure reason')
        elif self.source is not None:raise ValidationError('Unconfirmed reading cannot contain source key')
        if self.state=='failed':_nonempty(self.reason,meaningful=True)
        elif self.reason is not None:raise ValidationError('Failure reason only belongs to failed reading')
        if self.source_sha is not None and (not isinstance(self.source_sha,str) or re.fullmatch('[0-9a-f]{40}',self.source_sha) is None):
            raise ValidationError('Canonical source commit required')

    @property
    def origin(self):return METHODS[self.state]

    def payload(self):
        from dataclasses import asdict
        return json.dumps({'state':self.state,'source':asdict(self.source) if self.source else None,
            'reason':self.reason,'source_sha':self.source_sha,'origin':self.origin},sort_keys=True,ensure_ascii=True,separators=(',',':'))

@dataclass(frozen=True)
class ReplyObservationRecord:
    id: int
    run_id: int
    message_id: int
    observation_key: str
    observed_at: datetime
    recorded_at: datetime
    reading: ReplyReading
    result: str
    effective_revision: int | None

@dataclass(frozen=True)
class ReplyVersionRecord:
    message_id: int
    revision: int
    created_by_observation_id: int
    recorded_at: datetime
    state: str
    source: MessageKey | None

@dataclass(frozen=True)
class ReplyRecord:
    key: MessageKey
    current: ReplyVersionRecord | None
    latest: ReplyObservationRecord | None
    conflicted: bool

    @property
    def state(self):
        return self.current.state if self.current else ('failed' if self.latest else 'unchecked')


def enabled(store):return store._connection.execute('PRAGMA user_version').fetchone()[0]>=4


def message_id(store,key):
    if not isinstance(key,MessageKey):raise ValidationError('MessageKey required')
    row=store._connection.execute('SELECT id FROM messages WHERE source_system=? AND identity_namespace=? AND chat_id=? AND source_message_id=?',
        (key.source_system,key.identity_namespace,key.chat_id,key.source_message_id)).fetchone()
    return row[0] if row else None


def observations(store,key,run_id=None):
    if not enabled(store):return ()
    mid=message_id(store,key)
    if mid is None:return ()
    rows=store._connection.execute('SELECT id,run_id,message_id,observation_key,observed_at,recorded_at,payload_json,result,effective_revision FROM reply_observations WHERE message_id=?'+(' AND run_id=?' if run_id is not None else '')+' ORDER BY id',
        (mid,) if run_id is None else (mid,run_id))
    result=[]
    for row in rows:
        payload=json.loads(row[6]);source=MessageKey(**payload['source']) if payload['source'] is not None else None
        reading=ReplyReading(key,row[4],payload['state'],source,payload['reason'],payload['source_sha'])
        if payload['origin']!=reading.origin:raise StorageError('Reply provenance does not match state')
        if json.loads(reading.payload())!=payload:raise StorageError('Noncanonical reply payload')
        result.append(ReplyObservationRecord(*row[:4],_utc(row[4]),_utc(row[5]),reading,row[7],row[8]))
    return tuple(result)


def versions(store,key):
    if not enabled(store):return ()
    mid=message_id(store,key)
    if mid is None:return ()
    result=[]
    for row in store._connection.execute('SELECT message_id,revision,created_by_observation_id,recorded_at,state,source_json FROM reply_versions WHERE message_id=? ORDER BY revision',(mid,)):
        source=MessageKey(**json.loads(row[5])) if row[5] is not None else None
        result.append(ReplyVersionRecord(*row[:3],_utc(row[3]),row[4],source))
    return tuple(result)


def record(store,key):
    if message_id(store,key) is None:return None
    obs=observations(store,key);vs=versions(store,key)
    return ReplyRecord(key,vs[-1] if vs else None,obs[-1] if obs else None,any(o.result=='conflict' for o in obs))


def outcome(current,reading):
    if reading.state=='failed':return 'failed'
    if current is None:return 'accepted'
    return 'no_change' if (current.state,current.source)==(reading.state,reading.source) else 'conflict'


def observe(store,run_id,observation_key,reading):
    from .sqlite import _run_id
    _run_id(run_id);_nonempty(observation_key)
    if not isinstance(reading,ReplyReading):raise ValidationError('ReplyReading required')
    with store._write():
        if not enabled(store):raise ValidationError('Explicit verified-backup reply schema extension required')
        mid=message_id(store,reading.key)
        if mid is None:raise ValidationError('Reply must already exist in Store')
        previous=store._connection.execute('SELECT message_id,observed_at,payload_json,id FROM reply_observations WHERE run_id=? AND observation_key=?',(run_id,observation_key)).fetchone()
        if previous is not None:
            if previous[:3]!=(mid,_utc_text(reading.observed_at),reading.payload()):raise IdempotencyConflictError('Different reply reading under existing observation key')
            return next(o for o in observations(store,reading.key) if o.id==previous[3])
        run=store._fetch_run(run_id)
        if (run.source_system,run.identity_namespace,run.chat_id)!=(reading.key.source_system,reading.key.identity_namespace,reading.key.chat_id):raise ScopeMismatchError('Reply outside run scope')
        if run.status!='running':raise RunStateError('Reply observation requires running run')
        prior=record(store,reading.key)
        if prior.latest and reading.observed_at<prior.latest.observed_at:raise StaleObservationError('Reply reading predates last reading')
        result=outcome(prior.current,reading)
        revision=1 if result=='accepted' else prior.current.revision if prior.current else None
        stamp=_utc_text(store._service_time())
        oid=store._connection.execute('INSERT INTO reply_observations(run_id,message_id,observation_key,observed_at,recorded_at,payload_json,result,effective_revision) VALUES(?,?,?,?,?,?,?,?)',
             (run_id,mid,observation_key,_utc_text(reading.observed_at),stamp,reading.payload(),result,revision)).lastrowid
        if result=='accepted':
            from dataclasses import asdict
            source=json.dumps(asdict(reading.source),sort_keys=True,separators=(',',':')) if reading.source else None
            store._connection.execute('INSERT INTO reply_versions VALUES(?,1,?,?,?,?)',(mid,oid,stamp,reading.state,source))
        return next(o for o in observations(store,reading.key) if o.id==oid)


def validate(store):
    """Replay only reply acceptance, never rewrite message or source history."""
    for row in store._connection.execute('SELECT source_system,identity_namespace,chat_id,source_message_id FROM messages'):
        key=MessageKey(*row);obs=observations(store,key);vs=versions(store,key)
        current=None;last=None
        for o in obs:
            run=store._fetch_run(o.run_id)
            if (run.source_system,run.identity_namespace,run.chat_id)!=(key.source_system,key.identity_namespace,key.chat_id):raise StorageError('Reply run scope mismatch')
            if last and o.observed_at<last:raise StorageError('Nonmonotonic reply history')
            last=o.observed_at
            expected=outcome(current,o.reading)
            revision=1 if expected=='accepted' else current.revision if current else None
            if (o.result,o.effective_revision)!=(expected,revision):raise StorageError('Reply acceptance history inconsistent')
            if expected=='accepted':
                if len(vs)!=1:raise StorageError('Reply version history inconsistent')
                current=vs[0]
                if (current.revision,current.created_by_observation_id,current.recorded_at,current.state,current.source)!=(1,o.id,o.recorded_at,o.reading.state,o.reading.source):raise StorageError('Reply version differs from accepted reading')
        if len(vs)!=(1 if current else 0):raise StorageError('Orphan reply version')
    for table in ('reply_observations','reply_versions'):
        for row in store._connection.execute(f'SELECT * FROM {table}'):
            if any(type(row[i]) is not int for i in ((0,1,2) if table=='reply_observations' else (0,1,2))):raise StorageError('Reply integer metadata invalid')
    for (stamp,) in store._connection.execute('SELECT recorded_at FROM reply_versions'):
        if stamp!=_utc_text(_utc(stamp)):raise StorageError('Noncanonical reply version timestamp')
    for observed,recorded,payload in store._connection.execute('SELECT observed_at,recorded_at,payload_json FROM reply_observations'):
        if observed!=_utc_text(_utc(observed)) or recorded!=_utc_text(_utc(recorded)):raise StorageError('Noncanonical reply timestamp')
