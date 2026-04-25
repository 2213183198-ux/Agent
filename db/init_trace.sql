CREATE SCHEMA IF NOT EXISTS trace;

CREATE TABLE trace.trace_records (
    trace_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id UUID NOT NULL,
    message_id UUID,
    steps JSONB NOT NULL DEFAULT '[]',
    final_sql TEXT,
    result_json JSONB,
    chart_json JSONB,
    report_md TEXT,
    llm_tokens INTEGER,
    duration_ms INTEGER,
    status VARCHAR(20) NOT NULL DEFAULT 'running',
    error_msg TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finished_at TIMESTAMPTZ
);

ALTER TABLE trace.trace_records
    ADD CONSTRAINT fk_trace_session
    FOREIGN KEY (session_id)
    REFERENCES system.sessions(session_id)
    ON DELETE CASCADE;

ALTER TABLE trace.trace_records
    ADD CONSTRAINT fk_trace_message
    FOREIGN KEY (message_id)
    REFERENCES system.messages(message_id)
    ON DELETE SET NULL;

CREATE INDEX idx_trace_session_id ON trace.trace_records(session_id);
CREATE INDEX idx_trace_status ON trace.trace_records(status);
CREATE INDEX idx_trace_created_at ON trace.trace_records(created_at);
