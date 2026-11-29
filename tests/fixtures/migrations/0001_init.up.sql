CREATE TABLE IF NOT EXISTS tenant_items (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    title TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE tenant_items ENABLE ROW LEVEL SECURITY;
ALTER TABLE tenant_items FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS tenant_items_isolation ON tenant_items;
CREATE POLICY tenant_items_isolation
ON tenant_items
USING (tenant_id = NULLIF(CURRENT_SETTING('app.tenant_id', TRUE), ''))
WITH CHECK (tenant_id = NULLIF(CURRENT_SETTING('app.tenant_id', TRUE), ''));
