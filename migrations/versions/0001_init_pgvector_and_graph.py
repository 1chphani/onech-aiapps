"""Initialize pgvector, ltree, and SQL/PGQ-ready graph_nodes & graph_edges tables.

Target: Amazon RDS for PostgreSQL 18.3-R2 (pgvector 0.8.1+, CVE-2026-3172 fix).
Graph queries use standard WITH RECURSIVE CTEs + CYCLE detection today and map
1-to-1 onto SQL/PGQ CREATE PROPERTY GRAPH when PostgreSQL ships it.

Revision ID: 0001_init_pgvector_and_graph
Revises:
Create Date: 2026-11-29
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0001_init_pgvector_and_graph"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("CREATE EXTENSION IF NOT EXISTS ltree")

    # Vertex table (1024-dim default matches Cohere Embed Multilingual v3 in ap-southeast-1)
    op.execute(
        """
        CREATE TABLE graph_nodes (
            id          UUID PRIMARY KEY DEFAULT uuidv7(),
            tenant_id   TEXT NOT NULL,
            label       TEXT NOT NULL,
            name        TEXT NOT NULL,
            path        LTREE,
            properties  JSONB NOT NULL DEFAULT '{}'::jsonb,
            embedding   VECTOR(1024),
            created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX ix_graph_nodes_tenant_label ON graph_nodes (tenant_id, label)")
    op.execute("CREATE INDEX ix_graph_nodes_path_gist ON graph_nodes USING GIST (path)")
    op.execute("CREATE INDEX ix_graph_nodes_props_gin ON graph_nodes USING GIN (properties jsonb_path_ops)")
    op.execute(
        """
        CREATE INDEX ix_graph_nodes_embedding_hnsw
        ON graph_nodes USING hnsw (embedding vector_cosine_ops)
        """
    )

    # Directed edge table (bidirectional B-tree indexes for fast WITH RECURSIVE traversals)
    op.execute(
        """
        CREATE TABLE graph_edges (
            id          UUID PRIMARY KEY DEFAULT uuidv7(),
            tenant_id   TEXT NOT NULL,
            source_id   UUID NOT NULL REFERENCES graph_nodes (id) ON DELETE CASCADE,
            target_id   UUID NOT NULL REFERENCES graph_nodes (id) ON DELETE CASCADE,
            relation    TEXT NOT NULL,
            weight      DOUBLE PRECISION NOT NULL DEFAULT 1.0,
            properties  JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_graph_edges_unique UNIQUE (tenant_id, source_id, target_id, relation)
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_graph_edges_out ON graph_edges (tenant_id, source_id, relation)"
    )
    op.execute(
        "CREATE INDEX ix_graph_edges_in ON graph_edges (tenant_id, target_id, relation)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS graph_edges")
    op.execute("DROP TABLE IF EXISTS graph_nodes")
