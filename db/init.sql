SET NAMES utf8mb4;

CREATE TABLE IF NOT EXISTS schema_versions (
    version VARCHAR(32) NOT NULL PRIMARY KEY,
    description VARCHAR(255) NOT NULL,
    applied_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS incidents (
    id CHAR(36) NOT NULL PRIMARY KEY,
    incident_code VARCHAR(40) NOT NULL,
    title VARCHAR(255) NOT NULL,
    service_name VARCHAR(128) NOT NULL,
    environment VARCHAR(32) NOT NULL,
    severity VARCHAR(8) NOT NULL,
    status VARCHAR(24) NOT NULL,
    symptoms TEXT NOT NULL,
    detected_at DATETIME(6) NOT NULL,
    resolved_at DATETIME(6) NULL,
    assigned_to VARCHAR(128) NOT NULL,
    created_at DATETIME(6) NOT NULL,
    updated_at DATETIME(6) NOT NULL,
    version INT UNSIGNED NOT NULL DEFAULT 1,
    UNIQUE KEY uk_incidents_code (incident_code),
    KEY idx_incidents_status_created (status, created_at),
    KEY idx_incidents_service (service_name, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS incident_events (
    id CHAR(36) NOT NULL PRIMARY KEY,
    incident_id CHAR(36) NOT NULL,
    event_type VARCHAR(64) NOT NULL,
    actor_id VARCHAR(128) NOT NULL,
    payload_json JSON NOT NULL,
    created_at DATETIME(6) NOT NULL,
    KEY idx_incident_events_timeline (incident_id, created_at),
    CONSTRAINT fk_events_incident FOREIGN KEY (incident_id)
        REFERENCES incidents(id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS diagnoses (
    id CHAR(36) NOT NULL PRIMARY KEY,
    incident_id CHAR(36) NOT NULL,
    hypothesis VARCHAR(1000) NOT NULL,
    confidence DECIMAL(5,4) NOT NULL,
    status VARCHAR(24) NOT NULL,
    details_json JSON NOT NULL,
    created_by VARCHAR(128) NOT NULL,
    created_at DATETIME(6) NOT NULL,
    KEY idx_diagnoses_incident (incident_id, created_at),
    CONSTRAINT fk_diagnoses_incident FOREIGN KEY (incident_id)
        REFERENCES incidents(id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS evidence (
    id CHAR(36) NOT NULL PRIMARY KEY,
    incident_id CHAR(36) NOT NULL,
    kind VARCHAR(48) NOT NULL,
    source VARCHAR(255) NOT NULL,
    redacted_summary TEXT NOT NULL,
    checksum_sha256 CHAR(64) NOT NULL,
    metadata_json JSON NOT NULL,
    collector VARCHAR(128) NOT NULL,
    collected_at DATETIME(6) NOT NULL,
    KEY idx_evidence_incident (incident_id, collected_at),
    KEY idx_evidence_checksum (checksum_sha256),
    CONSTRAINT fk_evidence_incident FOREIGN KEY (incident_id)
        REFERENCES incidents(id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS approvals (
    id CHAR(36) NOT NULL PRIMARY KEY,
    incident_id CHAR(36) NOT NULL,
    action_type VARCHAR(64) NOT NULL,
    requested_by VARCHAR(128) NOT NULL,
    requested_at DATETIME(6) NOT NULL,
    status VARCHAR(24) NOT NULL,
    approved_by VARCHAR(128) NULL,
    approved_at DATETIME(6) NULL,
    change_ticket VARCHAR(128) NOT NULL,
    expires_at DATETIME(6) NOT NULL,
    decision_note TEXT NOT NULL,
    KEY idx_approvals_incident (incident_id, requested_at),
    KEY idx_approvals_status (status, expires_at),
    CONSTRAINT fk_approvals_incident FOREIGN KEY (incident_id)
        REFERENCES incidents(id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS recoveries (
    id CHAR(36) NOT NULL PRIMARY KEY,
    incident_id CHAR(36) NOT NULL,
    approval_id CHAR(36) NOT NULL,
    action VARCHAR(255) NOT NULL,
    idempotency_key VARCHAR(128) NOT NULL,
    status VARCHAR(24) NOT NULL,
    operator VARCHAR(128) NOT NULL,
    verification_json JSON NOT NULL,
    started_at DATETIME(6) NOT NULL,
    completed_at DATETIME(6) NULL,
    UNIQUE KEY uk_recoveries_idempotency (idempotency_key),
    KEY idx_recoveries_incident (incident_id, started_at),
    CONSTRAINT fk_recoveries_incident FOREIGN KEY (incident_id)
        REFERENCES incidents(id) ON DELETE RESTRICT,
    CONSTRAINT fk_recoveries_approval FOREIGN KEY (approval_id)
        REFERENCES approvals(id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS health_probes (
    probe_token CHAR(32) NOT NULL PRIMARY KEY,
    created_at DATETIME(6) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS simulation_injections (
    id VARCHAR(80) NOT NULL PRIMARY KEY,
    scenario_id VARCHAR(80) NOT NULL,
    anchor_at DATETIME(6) NOT NULL,
    status VARCHAR(24) NOT NULL,
    raw_count INT UNSIGNED NOT NULL,
    clean_count INT UNSIGNED NOT NULL,
    dropped_count INT UNSIGNED NOT NULL,
    metadata_json JSON NOT NULL,
    created_at DATETIME(6) NOT NULL,
    KEY idx_simulation_injections_scenario (scenario_id, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS simulation_telemetry (
    id CHAR(36) NOT NULL PRIMARY KEY,
    scenario_id VARCHAR(80) NOT NULL,
    injection_id VARCHAR(80) NOT NULL,
    record_type VARCHAR(24) NOT NULL,
    source VARCHAR(32) NOT NULL,
    source_id VARCHAR(160) NOT NULL,
    event_time DATETIME(6) NOT NULL,
    payload_json JSON NOT NULL,
    checksum_sha256 CHAR(64) NOT NULL,
    created_at DATETIME(6) NOT NULL,
    UNIQUE KEY uk_simulation_telemetry_source (scenario_id, injection_id, source_id),
    KEY idx_simulation_telemetry_window (injection_id, record_type, event_time),
    CONSTRAINT fk_telemetry_injection FOREIGN KEY (injection_id)
        REFERENCES simulation_injections(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS diagnostic_runs (
    id CHAR(36) NOT NULL PRIMARY KEY,
    scenario_id VARCHAR(80) NOT NULL,
    injection_id VARCHAR(80) NOT NULL,
    actor_id VARCHAR(128) NOT NULL,
    status VARCHAR(24) NOT NULL,
    root_cause VARCHAR(1000) NOT NULL,
    confidence DECIMAL(5,4) NOT NULL,
    summary TEXT NOT NULL,
    window_start DATETIME(6) NULL,
    window_end DATETIME(6) NULL,
    counts_json JSON NOT NULL,
    result_json LONGTEXT NOT NULL,
    error_message TEXT NOT NULL,
    created_at DATETIME(6) NOT NULL,
    completed_at DATETIME(6) NULL,
    KEY idx_diagnostic_runs_created (created_at),
    KEY idx_diagnostic_runs_scenario (scenario_id, injection_id),
    CONSTRAINT fk_diagnostic_injection FOREIGN KEY (injection_id)
        REFERENCES simulation_injections(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS diagnostic_alerts (
    id CHAR(36) NOT NULL PRIMARY KEY,
    run_id CHAR(36) NOT NULL,
    fingerprint CHAR(64) NOT NULL,
    category VARCHAR(48) NOT NULL,
    source VARCHAR(32) NOT NULL,
    severity VARCHAR(16) NOT NULL,
    signature VARCHAR(512) NOT NULL,
    first_seen DATETIME(6) NOT NULL,
    last_seen DATETIME(6) NOT NULL,
    occurrence_count INT UNSIGNED NOT NULL,
    cache_duplicate TINYINT NOT NULL,
    dedup_count INT UNSIGNED NOT NULL,
    sample_json JSON NOT NULL,
    UNIQUE KEY uk_diagnostic_alert_run (run_id, fingerprint),
    CONSTRAINT fk_diagnostic_alert_run FOREIGN KEY (run_id)
        REFERENCES diagnostic_runs(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS diagnostic_evidence (
    id CHAR(36) NOT NULL PRIMARY KEY,
    run_id CHAR(36) NOT NULL,
    kind VARCHAR(24) NOT NULL,
    source VARCHAR(32) NOT NULL,
    observed_at DATETIME(6) NOT NULL,
    summary TEXT NOT NULL,
    metadata_json JSON NOT NULL,
    checksum_sha256 CHAR(64) NOT NULL,
    KEY idx_diagnostic_evidence_run (run_id, kind),
    CONSTRAINT fk_diagnostic_evidence_run FOREIGN KEY (run_id)
        REFERENCES diagnostic_runs(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS remediation_plans (
    id CHAR(36) NOT NULL PRIMARY KEY,
    incident_id CHAR(36) NOT NULL,
    diagnostic_run_id CHAR(36) NOT NULL,
    injection_id VARCHAR(80) NOT NULL,
    scenario_id VARCHAR(80) NOT NULL,
    diagnosis_id CHAR(36) NOT NULL,
    status VARCHAR(32) NOT NULL,
    proposed_by VARCHAR(128) NOT NULL,
    root_cause VARCHAR(1000) NOT NULL,
    confidence DECIMAL(5,4) NOT NULL,
    summary TEXT NOT NULL,
    manual_review_required TINYINT NOT NULL,
    assessment_json JSON NOT NULL,
    affected_scope_json JSON NOT NULL,
    actions_json JSON NOT NULL,
    rollback_json JSON NOT NULL,
    verification_conditions_json JSON NOT NULL,
    approval_id CHAR(36) NULL,
    reviewer_id VARCHAR(128) NULL,
    review_note TEXT NOT NULL,
    created_at DATETIME(6) NOT NULL,
    updated_at DATETIME(6) NOT NULL,
    UNIQUE KEY uk_remediation_plan_run (diagnostic_run_id),
    KEY idx_remediation_plans_incident (incident_id, created_at),
    CONSTRAINT fk_remediation_plan_incident FOREIGN KEY (incident_id)
        REFERENCES incidents(id) ON DELETE RESTRICT,
    CONSTRAINT fk_remediation_plan_diagnosis FOREIGN KEY (diagnosis_id)
        REFERENCES diagnoses(id) ON DELETE RESTRICT,
    CONSTRAINT fk_remediation_plan_approval FOREIGN KEY (approval_id)
        REFERENCES approvals(id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS recovery_drills (
    id CHAR(36) NOT NULL PRIMARY KEY,
    plan_id CHAR(36) NOT NULL,
    incident_id CHAR(36) NOT NULL,
    approval_id CHAR(36) NOT NULL,
    status VARCHAR(32) NOT NULL,
    dry_run TINYINT NOT NULL,
    operator_id VARCHAR(128) NOT NULL,
    idempotency_key VARCHAR(128) NOT NULL,
    request_hash CHAR(64) NOT NULL,
    verification_profile VARCHAR(32) NOT NULL,
    state_before_json JSON NOT NULL,
    state_after_json JSON NOT NULL,
    synthetic_metrics_json JSON NOT NULL,
    verification_json JSON NOT NULL,
    rollback_json JSON NOT NULL,
    created_at DATETIME(6) NOT NULL,
    completed_at DATETIME(6) NULL,
    UNIQUE KEY uk_recovery_drill_idempotency (idempotency_key),
    KEY idx_recovery_drills_plan (plan_id, created_at),
    CONSTRAINT fk_recovery_drill_plan FOREIGN KEY (plan_id)
        REFERENCES remediation_plans(id) ON DELETE RESTRICT,
    CONSTRAINT fk_recovery_drill_incident FOREIGN KEY (incident_id)
        REFERENCES incidents(id) ON DELETE RESTRICT,
    CONSTRAINT fk_recovery_drill_approval FOREIGN KEY (approval_id)
        REFERENCES approvals(id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS evidence_collections (
    id CHAR(36) NOT NULL PRIMARY KEY,
    execution_mode VARCHAR(32) NOT NULL,
    status VARCHAR(24) NOT NULL,
    scenario_id VARCHAR(80) NOT NULL,
    injection_id VARCHAR(80) NOT NULL,
    data_fidelity VARCHAR(32) NOT NULL,
    transport_id VARCHAR(80) NOT NULL,
    source_kinds_json JSON NOT NULL,
    counts_json JSON NOT NULL,
    request_hash CHAR(64) NOT NULL,
    authorization_ref VARCHAR(128) NOT NULL DEFAULT '',
    requested_by VARCHAR(128) NOT NULL DEFAULT '',
    source_results_json JSON NOT NULL,
    read_policy_json JSON NOT NULL,
    partial TINYINT NOT NULL DEFAULT 0,
    window_start DATETIME(6) NULL,
    window_end DATETIME(6) NULL,
    network_calls INT UNSIGNED NOT NULL,
    estimated_cost_cny DECIMAL(12,4) NOT NULL,
    created_at DATETIME(6) NOT NULL,
    completed_at DATETIME(6) NULL,
    KEY idx_evidence_collections_created (created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS evidence_collection_records (
    id CHAR(36) NOT NULL PRIMARY KEY,
    collection_id CHAR(36) NOT NULL,
    source VARCHAR(32) NOT NULL,
    record_type VARCHAR(24) NOT NULL,
    source_id VARCHAR(160) NOT NULL,
    observed_at DATETIME(6) NOT NULL,
    payload_json JSON NOT NULL,
    checksum_sha256 CHAR(64) NOT NULL,
    provider_record_id VARCHAR(160) NOT NULL DEFAULT '',
    retrieved_at DATETIME(6) NULL,
    normalized_checksum_sha256 CHAR(64) NOT NULL DEFAULT '',
    redaction_fields_json JSON NULL,
    truncated TINYINT NOT NULL DEFAULT 0,
    created_at DATETIME(6) NOT NULL,
    UNIQUE KEY uk_evidence_collection_source (
        collection_id, record_type, source_id
    ),
    KEY idx_evidence_collection_records_source (
        collection_id, record_type, observed_at
    ),
    CONSTRAINT fk_evidence_collection_records_collection
        FOREIGN KEY (collection_id)
        REFERENCES evidence_collections(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

INSERT INTO schema_versions(version, description)
VALUES ('001', 'incident evidence approval recovery baseline')
ON DUPLICATE KEY UPDATE description = VALUES(description);

INSERT INTO schema_versions(version, description)
VALUES ('002', 'simulation telemetry and diagnostic runs')
ON DUPLICATE KEY UPDATE description = VALUES(description);

INSERT INTO schema_versions(version, description)
VALUES ('003', 'offline remediation approval and recovery drills')
ON DUPLICATE KEY UPDATE description = VALUES(description);

INSERT INTO schema_versions(version, description)
VALUES ('004', 'capability preflight and normalized evidence collection')
ON DUPLICATE KEY UPDATE description = VALUES(description);

INSERT INTO schema_versions(version, description)
VALUES ('005', 'S1 read-only evidence protocol and provenance')
ON DUPLICATE KEY UPDATE description = VALUES(description);

