"""DDL v1. Правила объединения наблюдений здесь не реализуются."""

SCHEMA_VERSION = 1
AUTHOR_SCHEMA_VERSION = 2


def _scope() -> str:
    return """
        source_system TEXT COLLATE BINARY NOT NULL CHECK(source_system = 'max'),
        identity_namespace TEXT COLLATE BINARY NOT NULL CHECK(identity_namespace = 'max_link'),
        chat_id TEXT COLLATE BINARY NOT NULL CHECK(length(chat_id) > 0),
    """


def _time_group(prefix: str) -> str:
    # Полная календарная валидация относится к будущему API входных моделей.
    return f"""
        CHECK ({prefix}_precision IN ('unknown','date','minute','second')),
        CHECK (
            ({prefix}_precision = 'unknown' AND {prefix}_value IS NULL AND {prefix}_zone IS NULL)
            OR
            ({prefix}_precision <> 'unknown'
             AND {prefix}_value IS NOT NULL AND length({prefix}_value) > 0
             AND {prefix}_raw IS NOT NULL AND length({prefix}_raw) > 0
             AND length({prefix}_value) = CASE {prefix}_precision
                 WHEN 'date' THEN 10 WHEN 'minute' THEN 16 WHEN 'second' THEN 19 END)
        ),
        CHECK ({prefix}_precision <> 'date' OR {prefix}_zone IS NULL),
        CHECK ({prefix}_zone IS NULL OR
            ({prefix}_zone GLOB '[+-][0-9][0-9]:[0-9][0-9]'
             AND substr({prefix}_zone,2,2) BETWEEN '00' AND '23'
             AND substr({prefix}_zone,5,2) BETWEEN '00' AND '59')),
        CHECK ({prefix}_raw IS NULL OR length({prefix}_raw) > 0)
    """


DDL = (
    f"""CREATE TABLE runs (
        id INTEGER PRIMARY KEY,
        {_scope()}
        adapter TEXT NOT NULL CHECK(adapter IN ('browser','bot')),
        started_at TEXT NOT NULL,
        finished_at TEXT,
        status TEXT NOT NULL DEFAULT 'running'
            CHECK(status IN ('running','succeeded','failed','interrupted')),
        requested_from TEXT,
        requested_to TEXT,
        coverage_status TEXT NOT NULL DEFAULT 'unknown'
            CHECK(coverage_status IN ('unknown','partial','complete')),
        coverage_reason TEXT,
        error_code TEXT,
        UNIQUE(id, source_system, identity_namespace, chat_id),
        CHECK ((requested_from IS NULL AND requested_to IS NULL) OR
            (requested_from IS NOT NULL AND requested_to IS NOT NULL AND requested_from < requested_to)),
        CHECK ((status = 'running' AND finished_at IS NULL) OR
            (status <> 'running' AND finished_at IS NOT NULL)),
        CHECK (status <> 'running' OR coverage_status = 'unknown'),
        CHECK (coverage_status <> 'complete' OR
            (status = 'succeeded' AND requested_from IS NOT NULL AND requested_to IS NOT NULL)),
        CHECK (coverage_status = 'unknown' OR
            (coverage_reason IS NOT NULL AND length(coverage_reason) > 0)),
        CHECK ((status = 'failed' AND error_code IS NOT NULL AND length(error_code) > 0) OR
            (status <> 'failed' AND error_code IS NULL))
    ) STRICT""",
    f"""CREATE TABLE messages (
        id INTEGER PRIMARY KEY,
        {_scope()}
        source_message_id TEXT COLLATE BINARY NOT NULL CHECK(length(source_message_id) > 0),
        first_seen_at TEXT NOT NULL,
        last_seen_at TEXT NOT NULL,
        last_present_at TEXT,
        UNIQUE(source_system, identity_namespace, chat_id, source_message_id),
        UNIQUE(id, source_system, identity_namespace, chat_id),
        CHECK(first_seen_at <= last_seen_at),
        CHECK(last_present_at IS NULL OR last_present_at <= last_seen_at)
    ) STRICT""",
    f"""CREATE TABLE observations (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        run_id INTEGER NOT NULL,
        message_id INTEGER NOT NULL,
        {_scope()}
        observation_key TEXT COLLATE BINARY NOT NULL CHECK(length(observation_key) > 0),
        observed_at TEXT NOT NULL,
        recorded_at TEXT NOT NULL,
        payload_json TEXT NOT NULL CHECK(json_valid(payload_json)),
        result TEXT NOT NULL CHECK(result IN ('inserted','updated','no_change')),
        effective_revision INTEGER NOT NULL CHECK(effective_revision > 0),
        conflicts_json TEXT NOT NULL DEFAULT '[]'
            CHECK(json_valid(conflicts_json) AND json_type(conflicts_json) = 'array'),
        UNIQUE(run_id, observation_key),
        UNIQUE(id, message_id),
        FOREIGN KEY(run_id, source_system, identity_namespace, chat_id)
            REFERENCES runs(id, source_system, identity_namespace, chat_id),
        FOREIGN KEY(message_id, source_system, identity_namespace, chat_id)
            REFERENCES messages(id, source_system, identity_namespace, chat_id),
        FOREIGN KEY(message_id, effective_revision)
            REFERENCES message_versions(message_id, revision) DEFERRABLE INITIALLY DEFERRED
    ) STRICT""",
    f"""CREATE TABLE message_versions (
        message_id INTEGER NOT NULL,
        revision INTEGER NOT NULL CHECK(revision > 0),
        created_by_observation_id INTEGER NOT NULL UNIQUE,
        recorded_at TEXT NOT NULL,
        text TEXT,
        author_name TEXT,
        author_name_origin TEXT,
        message_time_raw TEXT,
        message_time_value TEXT,
        message_time_precision TEXT NOT NULL DEFAULT 'unknown',
        message_time_zone TEXT,
        availability TEXT NOT NULL DEFAULT 'unknown'
            CHECK(availability IN ('unknown','present','unavailable','deleted_confirmed')),
        last_content_change_detected_at TEXT,
        last_source_edit_detected_at TEXT,
        source_edited_at_value TEXT,
        source_edited_at_precision TEXT NOT NULL DEFAULT 'unknown',
        source_edited_at_zone TEXT,
        source_edited_at_raw TEXT,
        source_edit_event_key TEXT COLLATE BINARY,
        source_edit_evidence_raw TEXT,
        PRIMARY KEY(message_id, revision),
        FOREIGN KEY(message_id) REFERENCES messages(id),
        FOREIGN KEY(created_by_observation_id, message_id) REFERENCES observations(id, message_id),
        CHECK ((author_name IS NULL AND author_name_origin IS NULL) OR
            (author_name IS NOT NULL AND length(author_name) > 0 AND author_name_origin IS NOT NULL
             AND author_name_origin IN ('message_header','profile','group_continuation'))),
        CHECK ((source_edit_event_key IS NULL AND source_edit_evidence_raw IS NULL
                AND last_source_edit_detected_at IS NULL) OR
            (source_edit_event_key IS NOT NULL AND length(source_edit_event_key) > 0
             AND source_edit_evidence_raw IS NOT NULL AND length(source_edit_evidence_raw) > 0
             AND last_source_edit_detected_at IS NOT NULL)),
        {_time_group('message_time')},
        {_time_group('source_edited_at')}
    ) STRICT""",
    "CREATE INDEX observations_message_order ON observations(message_id, id)",
    "CREATE INDEX observations_message_time ON observations(message_id, observed_at)",
)

# Explicit opt-in extension; old databases and backups remain readable unchanged.
AUTHOR_DDL = tuple(sql.replace("'message_header','profile','group_continuation'", "'message_header','profile','group_continuation','reply_panel'") for sql in DDL)


CATALOG_SCHEMA_VERSION = 3
CATALOG_TABLES = ('terminal_imports', 'terminal_versions')
CATALOG_DDL = (
    """CREATE TABLE terminal_imports (
        id INTEGER PRIMARY KEY,
        recorded_at TEXT NOT NULL,
        source_name TEXT NOT NULL,
        source_sha256 TEXT NOT NULL CHECK(length(source_sha256)=64),
        worksheet TEXT NOT NULL CHECK(worksheet='Справочник'),
        plan_sha256 TEXT NOT NULL CHECK(length(plan_sha256)=64),
        row_count INTEGER NOT NULL CHECK(row_count>0),
        added INTEGER NOT NULL CHECK(added>=0),
        changed INTEGER NOT NULL CHECK(changed>=0),
        CHECK(added+changed>0 AND added+changed<=row_count)
    )""",
    """CREATE TABLE terminal_versions (
        code TEXT NOT NULL COLLATE BINARY,
        revision INTEGER NOT NULL CHECK(revision>0),
        name TEXT NOT NULL,
        division_code TEXT,
        division TEXT,
        region_code TEXT NOT NULL,
        region TEXT NOT NULL,
        import_id INTEGER NOT NULL REFERENCES terminal_imports(id),
        source_row INTEGER NOT NULL CHECK(source_row>=2),
        PRIMARY KEY(code, revision),
        UNIQUE(code,import_id),
        CHECK((division_code IS NULL) = (division IS NULL))
    )""",
)


REPLY_SCHEMA_VERSION = 4
REPLY_TABLES = ('reply_observations','reply_versions')
REPLY_DDL = (
    """CREATE TABLE reply_observations (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        run_id INTEGER NOT NULL REFERENCES runs(id),
        message_id INTEGER NOT NULL REFERENCES messages(id),
        observation_key TEXT NOT NULL CHECK(length(observation_key)>0),
        observed_at TEXT NOT NULL,
        recorded_at TEXT NOT NULL,
        payload_json TEXT NOT NULL CHECK(json_valid(payload_json)),
        result TEXT NOT NULL CHECK(result IN ('accepted','no_change','failed','conflict')),
        effective_revision INTEGER,
        UNIQUE(run_id,observation_key),
        FOREIGN KEY(message_id,effective_revision) REFERENCES reply_versions(message_id,revision) DEFERRABLE INITIALLY DEFERRED
    )""",
    """CREATE TABLE reply_versions (
        message_id INTEGER NOT NULL REFERENCES messages(id),
        revision INTEGER NOT NULL CHECK(revision>0),
        created_by_observation_id INTEGER NOT NULL UNIQUE REFERENCES reply_observations(id) DEFERRABLE INITIALLY DEFERRED,
        recorded_at TEXT NOT NULL,
        state TEXT NOT NULL CHECK(state IN ('confirmed','no_quote_checked')),
        source_json TEXT,
        PRIMARY KEY(message_id,revision),
        CHECK((state='confirmed' AND source_json IS NOT NULL AND json_valid(source_json)) OR (state='no_quote_checked' AND source_json IS NULL))
    )""",
)


CASE_SCHEMA_VERSION = 5
CASE_TABLES = ('violation_cases', 'case_decisions', 'case_members', 'case_noop_receipts')
CASE_DDL = (
    """CREATE TABLE violation_cases (
        id TEXT COLLATE BINARY PRIMARY KEY CHECK(length(id)=36)
    ) STRICT""",
    """CREATE TABLE case_decisions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        operation_key TEXT COLLATE BINARY NOT NULL UNIQUE CHECK(length(operation_key)>0),
        recorded_at TEXT NOT NULL,
        kind TEXT NOT NULL CHECK(kind IN ('link','merge','undo')),
        actor TEXT NOT NULL CHECK(length(actor)>0),
        reason TEXT NOT NULL CHECK(length(reason)>0),
        request_json TEXT NOT NULL CHECK(json_valid(request_json)),
        before_json TEXT NOT NULL CHECK(json_valid(before_json) AND json_type(before_json)='object'),
        after_json TEXT NOT NULL CHECK(json_valid(after_json) AND json_type(after_json)='object'),
        source_versions_json TEXT NOT NULL CHECK(json_valid(source_versions_json) AND json_type(source_versions_json)='object'),
        undo_of INTEGER UNIQUE REFERENCES case_decisions(id),
        CHECK((kind='undo')=(undo_of IS NOT NULL))
    ) STRICT""",
    """CREATE TABLE case_members (
        message_id INTEGER PRIMARY KEY REFERENCES messages(id),
        case_id TEXT COLLATE BINARY NOT NULL REFERENCES violation_cases(id)
    ) STRICT""",
    """CREATE TABLE case_noop_receipts (
        operation_key TEXT COLLATE BINARY PRIMARY KEY CHECK(length(operation_key)>0),
        recorded_at TEXT NOT NULL,
        request_json TEXT NOT NULL CHECK(json_valid(request_json)),
        case_revision INTEGER NOT NULL REFERENCES case_decisions(id),
        after_json TEXT NOT NULL CHECK(json_valid(after_json) AND json_type(after_json)='object')
    ) STRICT""",
)

# Version 6 belongs to the unmerged case-split prototype and is not accepted.
FLIGHT_SCHEMA_VERSION = 7
FLIGHT_TABLES = ('flight_decisions', 'flight_decision_state')
FLIGHT_DDL = (
    """CREATE TABLE flight_decisions (
        id INTEGER PRIMARY KEY,
        operation_key TEXT NOT NULL UNIQUE,
        message_id INTEGER NOT NULL REFERENCES messages(id),
        source_revision INTEGER NOT NULL,
        recorded_at TEXT NOT NULL,
        kind TEXT NOT NULL CHECK(kind IN ('apply','undo')),
        actor TEXT NOT NULL,
        reason TEXT NOT NULL CHECK(length(reason) BETWEEN 1 AND 255),
        number TEXT,
        undo_of INTEGER UNIQUE REFERENCES flight_decisions(id),
        request_json TEXT NOT NULL CHECK(json_valid(request_json)),
        basis_json TEXT NOT NULL CHECK(json_valid(basis_json)),
        before_json TEXT NOT NULL CHECK(json_valid(before_json)),
        after_json TEXT NOT NULL CHECK(json_valid(after_json)),
        FOREIGN KEY(message_id,source_revision) REFERENCES message_versions(message_id,revision),
        CHECK((kind='undo')=(undo_of IS NOT NULL)),
        CHECK((kind='apply')=(number IS NOT NULL))
    ) STRICT""",
    """CREATE TABLE flight_decision_state (
        message_id INTEGER PRIMARY KEY REFERENCES messages(id),
        revision INTEGER NOT NULL REFERENCES flight_decisions(id),
        active_id INTEGER REFERENCES flight_decisions(id)
    ) STRICT""",
)

# Same message journal/state, extended with explicit manual exclusion.
EXCLUSION_SCHEMA_VERSION = 8
EXCLUSION_DDL = tuple(sql.replace("kind IN ('apply','undo')", "kind IN ('apply','exclude','undo')")
                      for sql in FLIGHT_DDL)


DIRECTORY_SCHEMA_VERSION = 9
DIRECTORY_TABLES = ('directory_countries', 'directory_operations', 'directory_terminals')
DIRECTORY_DDL = (
    """CREATE TABLE directory_countries (
        id INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
        name_key TEXT NOT NULL UNIQUE
    ) STRICT""",
    """CREATE TABLE directory_operations (
        id INTEGER PRIMARY KEY,
        operation_key TEXT NOT NULL UNIQUE,
        recorded_at TEXT NOT NULL,
        actor TEXT NOT NULL,
        request_json TEXT NOT NULL CHECK(json_valid(request_json)),
        source_import_id INTEGER REFERENCES terminal_imports(id),
        result_json TEXT NOT NULL CHECK(json_valid(result_json))
    ) STRICT""",
    """CREATE TABLE directory_terminals (
        code TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        country_id INTEGER NOT NULL REFERENCES directory_countries(id),
        organization_state TEXT NOT NULL CHECK(organization_state IN ('unknown','region_direct','division')),
        region_code TEXT,
        division_code TEXT,
        effective_from TEXT,
        operation_id INTEGER NOT NULL UNIQUE REFERENCES directory_operations(id),
        CHECK((organization_state='unknown' AND region_code IS NULL AND division_code IS NULL AND effective_from IS NULL)
          OR (organization_state='region_direct' AND region_code IS NOT NULL AND division_code IS NULL)
          OR (organization_state='division' AND region_code IS NOT NULL AND division_code IS NOT NULL))
    ) STRICT""",
)


STRUCTURE_SCHEMA_VERSION = 10
STRUCTURE_TABLES = ('catalog_structure_events',)
STRUCTURE_DDL = (
    """CREATE TABLE catalog_structure_events (
        id INTEGER PRIMARY KEY,
        operation_key TEXT NOT NULL UNIQUE,
        recorded_at TEXT NOT NULL,
        actor TEXT NOT NULL,
        request_json TEXT NOT NULL CHECK(json_valid(request_json)),
        before_json TEXT NOT NULL CHECK(json_valid(before_json)),
        after_json TEXT NOT NULL CHECK(json_valid(after_json)),
        receipt_json TEXT NOT NULL CHECK(json_valid(receipt_json))
    ) STRICT""",
)


MANUAL_AUTHOR_DDL = (
    '''CREATE TABLE manual_author_events (
        id INTEGER PRIMARY KEY,
        message_id INTEGER NOT NULL REFERENCES messages(id),
        name TEXT CHECK (name IS NULL OR length(trim(name)) > 0),
        recorded_at TEXT NOT NULL
    )''',
    'CREATE INDEX manual_author_message ON manual_author_events(message_id, id)',
)
