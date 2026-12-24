CREATE TABLE workflow_executions (
    workflow_id UUID PRIMARY KEY,
    workflow_type TEXT NOT NULL CHECK (workflow_type = 'compare'),
    document_a_id UUID NOT NULL REFERENCES documents (id) ON DELETE RESTRICT,
    document_b_id UUID NOT NULL REFERENCES documents (id) ON DELETE RESTRICT,
    status TEXT NOT NULL CHECK (status IN ('running', 'completed', 'failed', 'interrupted')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    expires_at TIMESTAMPTZ NOT NULL,
    completed_at TIMESTAMPTZ,
    duration_ms INTEGER CHECK (duration_ms >= 0),
    steps JSONB NOT NULL DEFAULT '[]',
    result JSONB,
    error JSONB,
    CHECK (document_a_id <> document_b_id),
    CHECK (
        (status = 'running' AND completed_at IS NULL AND duration_ms IS NULL AND result IS NULL AND error IS NULL)
        OR (status = 'completed' AND completed_at IS NOT NULL AND duration_ms IS NOT NULL AND result IS NOT NULL AND error IS NULL)
        OR (status IN ('failed', 'interrupted') AND completed_at IS NOT NULL AND duration_ms IS NOT NULL AND result IS NULL AND error IS NOT NULL)
    )
);

CREATE INDEX workflow_created_idx ON workflow_executions (created_at DESC, workflow_id DESC);
CREATE INDEX workflow_running_expiry_idx ON workflow_executions (expires_at) WHERE status = 'running';
CREATE INDEX workflow_document_a_idx ON workflow_executions (document_a_id);
CREATE INDEX workflow_document_b_idx ON workflow_executions (document_b_id);
