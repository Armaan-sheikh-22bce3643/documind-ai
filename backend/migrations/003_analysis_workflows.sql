ALTER TABLE workflow_executions
    DROP CONSTRAINT workflow_executions_workflow_type_check,
    DROP CONSTRAINT workflow_executions_status_check,
    DROP CONSTRAINT workflow_executions_check,
    DROP CONSTRAINT workflow_executions_check1,
    ALTER COLUMN document_a_id DROP NOT NULL,
    ALTER COLUMN document_b_id DROP NOT NULL,
    ADD COLUMN document_id UUID REFERENCES documents (id) ON DELETE RESTRICT,
    ADD COLUMN operations JSONB NOT NULL DEFAULT '[]';

ALTER TABLE workflow_executions
    ADD CONSTRAINT workflow_document_shape CHECK (
        (workflow_type = 'compare' AND document_a_id IS NOT NULL AND document_b_id IS NOT NULL
            AND document_a_id <> document_b_id AND document_id IS NULL AND operations = '[]')
        OR (workflow_type = 'analyze' AND document_id IS NOT NULL
            AND document_a_id IS NULL AND document_b_id IS NULL
            AND jsonb_typeof(operations) = 'array' AND operations <> '[]' AND operations <@
                '["obligations","deadlines","financial_requirements","risk_indicators","responsibilities"]'::jsonb)
    ),
    ADD CONSTRAINT workflow_execution_outcome CHECK (
        (status = 'running' AND completed_at IS NULL AND duration_ms IS NULL AND result IS NULL AND error IS NULL)
        OR (status = 'completed' AND completed_at IS NOT NULL AND duration_ms IS NOT NULL AND result IS NOT NULL AND error IS NULL)
        OR (status = 'partial' AND workflow_type = 'analyze' AND completed_at IS NOT NULL AND duration_ms IS NOT NULL AND result IS NOT NULL)
        OR (status IN ('failed', 'interrupted') AND completed_at IS NOT NULL AND duration_ms IS NOT NULL AND result IS NULL AND error IS NOT NULL)
    );

CREATE INDEX workflow_document_idx ON workflow_executions (document_id) WHERE document_id IS NOT NULL;
