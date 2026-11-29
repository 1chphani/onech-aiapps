SELECT set_config('app.tenant_id', 'tenant-alpha', TRUE);

INSERT INTO tenant_items (id, tenant_id, title)
VALUES ('item-alpha-1', 'tenant-alpha', 'Alpha Invoice')
ON CONFLICT (id) DO NOTHING;

SELECT set_config('app.tenant_id', 'tenant-beta', TRUE);

INSERT INTO tenant_items (id, tenant_id, title)
VALUES ('item-beta-1', 'tenant-beta', 'Beta Invoice')
ON CONFLICT (id) DO NOTHING;
