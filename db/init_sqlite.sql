PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS schema_versions (
    version TEXT PRIMARY KEY,
    description TEXT NOT NULL,
    applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS incidents (
    id TEXT PRIMARY KEY,
    incident_code TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    service_name TEXT NOT NULL,
    environment TEXT NOT NULL,
    severity TEXT NOT NULL,
    status TEXT NOT NULL,
    symptoms TEXT NOT NULL,
    detected_at TEXT NOT NULL,
    resolved_at TEXT,
    assigned_to TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1
);

CREATE INDEX IF NOT EXISTS idx_incidents_status_created
ON incidents(status, created_at);

CREATE TABLE IF NOT EXISTS incident_events (
    id TEXT PRIMARY KEY,
    incident_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (incident_id) REFERENCES incidents(id) ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_incident_events_timeline
ON incident_events(incident_id, created_at);

CREATE TABLE IF NOT EXISTS diagnoses (
    id TEXT PRIMARY KEY,
    incident_id TEXT NOT NULL,
    hypothesis TEXT NOT NULL,
    confidence REAL NOT NULL CHECK (confidence BETWEEN 0 AND 1),
    status TEXT NOT NULL,
    details_json TEXT NOT NULL,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (incident_id) REFERENCES incidents(id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS evidence (
    id TEXT PRIMARY KEY,
    incident_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    source TEXT NOT NULL,
    redacted_summary TEXT NOT NULL,
    checksum_sha256 TEXT NOT NULL,
    metadata_json TEXT NOT NULL,
    collector TEXT NOT NULL,
    collected_at TEXT NOT NULL,
    FOREIGN KEY (incident_id) REFERENCES incidents(id) ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_evidence_incident
ON evidence(incident_id, collected_at);

CREATE TABLE IF NOT EXISTS approvals (
    id TEXT PRIMARY KEY,
    incident_id TEXT NOT NULL,
    action_type TEXT NOT NULL,
    requested_by TEXT NOT NULL,
    requested_at TEXT NOT NULL,
    status TEXT NOT NULL,
    approved_by TEXT,
    approved_at TEXT,
    change_ticket TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    decision_note TEXT NOT NULL,
    FOREIGN KEY (incident_id) REFERENCES incidents(id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS recoveries (
    id TEXT PRIMARY KEY,
    incident_id TEXT NOT NULL,
    approval_id TEXT NOT NULL,
    action TEXT NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL,
    operator TEXT NOT NULL,
    verification_json TEXT NOT NULL,
    started_at TEXT NOT NULL,
    completed_at TEXT,
    FOREIGN KEY (incident_id) REFERENCES incidents(id) ON DELETE RESTRICT,
    FOREIGN KEY (approval_id) REFERENCES approvals(id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS health_probes (
    probe_token TEXT PRIMARY KEY,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS simulation_injections (
    id TEXT PRIMARY KEY,
    scenario_id TEXT NOT NULL,
    anchor_at TEXT NOT NULL,
    status TEXT NOT NULL,
    raw_count INTEGER NOT NULL,
    clean_count INTEGER NOT NULL,
    dropped_count INTEGER NOT NULL,
    metadata_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_simulation_injections_scenario
ON simulation_injections(scenario_id, created_at);

CREATE TABLE IF NOT EXISTS simulation_telemetry (
    id TEXT PRIMARY KEY,
    scenario_id TEXT NOT NULL,
    injection_id TEXT NOT NULL,
    record_type TEXT NOT NULL,
    source TEXT NOT NULL,
    source_id TEXT NOT NULL,
    event_time TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    checksum_sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (scenario_id, injection_id, source_id),
    FOREIGN KEY (injection_id) REFERENCES simulation_injections(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_simulation_telemetry_window
ON simulation_telemetry(injection_id, record_type, event_time);

CREATE TABLE IF NOT EXISTS diagnostic_runs (
    id TEXT PRIMARY KEY,
    scenario_id TEXT NOT NULL,
    injection_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    status TEXT NOT NULL,
    root_cause TEXT NOT NULL,
    confidence REAL NOT NULL,
    summary TEXT NOT NULL,
    window_start TEXT,
    window_end TEXT,
    counts_json TEXT NOT NULL,
    result_json TEXT NOT NULL,
    error_message TEXT NOT NULL,
    created_at TEXT NOT NULL,
    completed_at TEXT,
    FOREIGN KEY (injection_id) REFERENCES simulation_injections(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_diagnostic_runs_created
ON diagnostic_runs(created_at);

CREATE TABLE IF NOT EXISTS diagnostic_alerts (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    category TEXT NOT NULL,
    source TEXT NOT NULL,
    severity TEXT NOT NULL,
    signature TEXT NOT NULL,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    occurrence_count INTEGER NOT NULL,
    cache_duplicate INTEGER NOT NULL,
    dedup_count INTEGER NOT NULL,
    sample_json TEXT NOT NULL,
    UNIQUE (run_id, fingerprint),
    FOREIGN KEY (run_id) REFERENCES diagnostic_runs(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS diagnostic_evidence (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    source TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    summary TEXT NOT NULL,
    metadata_json TEXT NOT NULL,
    checksum_sha256 TEXT NOT NULL,
    FOREIGN KEY (run_id) REFERENCES diagnostic_runs(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_diagnostic_evidence_run
ON diagnostic_evidence(run_id, kind);

CREATE TABLE IF NOT EXISTS remediation_plans (
    id TEXT PRIMARY KEY,
    incident_id TEXT NOT NULL,
    diagnostic_run_id TEXT NOT NULL UNIQUE,
    injection_id TEXT NOT NULL,
    scenario_id TEXT NOT NULL,
    diagnosis_id TEXT NOT NULL,
    status TEXT NOT NULL,
    proposed_by TEXT NOT NULL,
    root_cause TEXT NOT NULL,
    confidence REAL NOT NULL CHECK (confidence BETWEEN 0 AND 1),
    summary TEXT NOT NULL,
    manual_review_required INTEGER NOT NULL,
    assessment_json TEXT NOT NULL,
    affected_scope_json TEXT NOT NULL,
    actions_json TEXT NOT NULL,
    rollback_json TEXT NOT NULL,
    verification_conditions_json TEXT NOT NULL,
    approval_id TEXT,
    reviewer_id TEXT,
    review_note TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (incident_id) REFERENCES incidents(id) ON DELETE RESTRICT,
    FOREIGN KEY (diagnosis_id) REFERENCES diagnoses(id) ON DELETE RESTRICT,
    FOREIGN KEY (approval_id) REFERENCES approvals(id) ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_remediation_plans_incident
ON remediation_plans(incident_id, created_at);

CREATE TABLE IF NOT EXISTS recovery_drills (
    id TEXT PRIMARY KEY,
    plan_id TEXT NOT NULL,
    incident_id TEXT NOT NULL,
    approval_id TEXT NOT NULL,
    status TEXT NOT NULL,
    dry_run INTEGER NOT NULL,
    operator_id TEXT NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE,
    request_hash TEXT NOT NULL,
    verification_profile TEXT NOT NULL,
    state_before_json TEXT NOT NULL,
    state_after_json TEXT NOT NULL,
    synthetic_metrics_json TEXT NOT NULL,
    verification_json TEXT NOT NULL,
    rollback_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    completed_at TEXT,
    FOREIGN KEY (plan_id) REFERENCES remediation_plans(id) ON DELETE RESTRICT,
    FOREIGN KEY (incident_id) REFERENCES incidents(id) ON DELETE RESTRICT,
    FOREIGN KEY (approval_id) REFERENCES approvals(id) ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_recovery_drills_plan
ON recovery_drills(plan_id, created_at);

CREATE TABLE IF NOT EXISTS evidence_collections (
    id TEXT PRIMARY KEY,
    execution_mode TEXT NOT NULL,
    status TEXT NOT NULL,
    scenario_id TEXT NOT NULL,
    injection_id TEXT NOT NULL,
    data_fidelity TEXT NOT NULL,
    transport_id TEXT NOT NULL,
    source_kinds_json TEXT NOT NULL,
    counts_json TEXT NOT NULL,
    request_hash TEXT NOT NULL,
    authorization_ref TEXT NOT NULL DEFAULT '',
    requested_by TEXT NOT NULL DEFAULT '',
    source_results_json TEXT NOT NULL DEFAULT '[]',
    read_policy_json TEXT NOT NULL DEFAULT '{}',
    partial INTEGER NOT NULL DEFAULT 0,
    window_start TEXT,
    window_end TEXT,
    network_calls INTEGER NOT NULL,
    estimated_cost_cny REAL NOT NULL,
    created_at TEXT NOT NULL,
    completed_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_evidence_collections_created
ON evidence_collections(created_at);

CREATE TABLE IF NOT EXISTS evidence_collection_records (
    id TEXT PRIMARY KEY,
    collection_id TEXT NOT NULL,
    source TEXT NOT NULL,
    record_type TEXT NOT NULL,
    source_id TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    checksum_sha256 TEXT NOT NULL,
    provider_record_id TEXT NOT NULL DEFAULT '',
    retrieved_at TEXT,
    normalized_checksum_sha256 TEXT NOT NULL DEFAULT '',
    redaction_fields_json TEXT NOT NULL DEFAULT '[]',
    truncated INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    UNIQUE (collection_id, record_type, source_id),
    FOREIGN KEY (collection_id) REFERENCES evidence_collections(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_evidence_collection_records_source
ON evidence_collection_records(collection_id, record_type, observed_at);

INSERT OR IGNORE INTO schema_versions(version, description)
VALUES ('001', 'incident evidence approval recovery baseline');

INSERT OR IGNORE INTO schema_versions(version, description)
VALUES ('002', 'simulation telemetry and diagnostic runs');

INSERT OR IGNORE INTO schema_versions(version, description)
VALUES ('003', 'offline remediation approval and recovery drills');

INSERT OR IGNORE INTO schema_versions(version, description)
VALUES ('004', 'capability preflight and normalized evidence collection');

INSERT OR IGNORE INTO schema_versions(version, description)
VALUES ('005', 'S1 read-only evidence protocol and provenance');

