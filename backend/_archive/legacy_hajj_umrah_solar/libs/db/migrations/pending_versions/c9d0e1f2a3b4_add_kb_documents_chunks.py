"""Add tenant knowledge documents and chunks.

Revision ID: c9d0e1f2a3b4
Revises: b7c8d9e0f1a2

Promoted from ``pending_versions/o9p0q1r2s3t4_add_kb_documents_chunks.py``.
That pending revision stays on the unused StrixSol chain. This revision is the
knowledge store for the chatbot: ``kb_documents`` and ``kb_chunks``, with
``source_type`` limited to faq, policy, visa_guidance, hotel_description, and
package_description. Live prices stay on the calculator and catalog tools.

Create Date: 2026-10-09
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID


revision = "c9d0e1f2a3b4"
down_revision = "b7c8d9e0f1a2"
branch_labels = None
depends_on = None

EMBEDDING_DIM = 768
SOURCE_TYPES = (
    "faq",
    "policy",
    "visa_guidance",
    "hotel_description",
    "package_description",
)


def _enable_rls(table: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;")
    op.execute(f"DROP POLICY IF EXISTS {table}_tenant_isolation_policy ON {table};")
    op.execute(
        f"""
        CREATE POLICY {table}_tenant_isolation_policy ON {table}
        FOR ALL
        USING (tenant_id = current_setting('app.current_tenant_id', true))
        WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));
        """
    )
    op.execute(f"GRANT ALL ON {table} TO postgres;")


def _disable_rls(table: str) -> None:
    op.execute(f"DROP POLICY IF EXISTS {table}_tenant_isolation_policy ON {table};")
    op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY;")
    op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector;")
    source_list = ", ".join(f"'{item}'" for item in SOURCE_TYPES)
    op.create_table(
        "kb_documents",
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("source_type", sa.Text(), nullable=False),
        sa.Column("source_key", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column(
            "metadata",
            JSONB,
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.tenant_id"],
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "source_type",
            "source_key",
            name="uq_kb_documents_tenant_source",
        ),
        sa.CheckConstraint(
            f"source_type IN ({source_list})",
            name="ck_kb_documents_source_type",
        ),
    )
    op.create_index("idx_kb_documents_tenant_id", "kb_documents", ["tenant_id"])

    op.create_table(
        "kb_chunks",
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("document_id", UUID(as_uuid=True), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column(
            "metadata",
            JSONB,
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("embedding_model", sa.Text(), nullable=True),
        sa.Column("embedded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.tenant_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["kb_documents.id"],
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "document_id",
            "chunk_index",
            name="uq_kb_chunks_tenant_doc_index",
        ),
    )
    op.execute(f"ALTER TABLE kb_chunks ADD COLUMN embedding vector({EMBEDDING_DIM});")
    op.create_index("idx_kb_chunks_tenant_id", "kb_chunks", ["tenant_id"])
    op.create_index("idx_kb_chunks_document_id", "kb_chunks", ["document_id"])
    op.execute(
        """
        CREATE INDEX idx_kb_chunks_embedding_hnsw
        ON kb_chunks
        USING hnsw (embedding vector_cosine_ops)
        WHERE embedding IS NOT NULL;
        """
    )
    op.execute(
        """
        CREATE INDEX idx_kb_chunks_content_fts
        ON kb_chunks
        USING gin (to_tsvector('simple', content));
        """
    )
    _enable_rls("kb_documents")
    _enable_rls("kb_chunks")


def downgrade() -> None:
    _disable_rls("kb_chunks")
    _disable_rls("kb_documents")
    op.execute("DROP INDEX IF EXISTS idx_kb_chunks_content_fts;")
    op.execute("DROP INDEX IF EXISTS idx_kb_chunks_embedding_hnsw;")
    op.drop_index("idx_kb_chunks_document_id", table_name="kb_chunks")
    op.drop_index("idx_kb_chunks_tenant_id", table_name="kb_chunks")
    op.drop_table("kb_chunks")
    op.drop_index("idx_kb_documents_tenant_id", table_name="kb_documents")
    op.drop_table("kb_documents")
