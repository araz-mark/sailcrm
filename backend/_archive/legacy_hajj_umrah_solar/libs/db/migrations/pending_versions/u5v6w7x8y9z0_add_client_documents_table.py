"""Add client_documents table for lead Documents tab.

Revision ID: u5v6w7x8y9z0
Revises: t4u5v6w7x8y9

Stores metadata for CRM client files (passport / visa / photos / PDFs).
Binary objects live in Supabase Storage under ``uploads/documents/...``.

Note: ``lead_notes`` already exists from ``a3b4c5d6e7f8``; this revision
only adds ``client_documents`` (the pending ``a1b2c3d4e5n6`` script also
tried to recreate notes and must not be promoted as-is).

Create Date: 2026-08-10
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects.postgresql import UUID


revision = "u5v6w7x8y9z0"
down_revision = "t4u5v6w7x8y9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    client_document_type_enum = postgresql.ENUM(
        "passport",
        "cv",
        "bank_statement",
        "degree",
        "photo",
        "visa_document",
        "other",
        name="clientdocumenttype",
        create_type=False,
    )
    client_document_type_enum.create(op.get_bind(), checkfirst=True)

    op.create_table(
        "client_documents",
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("lead_id", UUID(as_uuid=True), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=True),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("storage_key", sa.String(length=512), nullable=False),
        sa.Column("mime_type", sa.String(length=128), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column(
            "document_type",
            client_document_type_enum,
            nullable=False,
            server_default=sa.text("'other'::clientdocumenttype"),
        ),
        sa.Column("uploaded_by", UUID(as_uuid=True), nullable=True),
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
            ["lead_id"],
            ["leads.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["uploaded_by"],
            ["users.id"],
            ondelete="SET NULL",
        ),
        sa.CheckConstraint("size_bytes > 0", name="ck_client_documents_size_positive"),
    )

    op.create_index("ix_client_documents_tenant_id", "client_documents", ["tenant_id"])
    op.create_index(
        "ix_client_documents_tenant_lead",
        "client_documents",
        ["tenant_id", "lead_id"],
    )
    op.create_index(
        "ix_client_documents_tenant_type",
        "client_documents",
        ["tenant_id", "document_type"],
    )
    op.create_index(
        "ix_client_documents_storage_key",
        "client_documents",
        ["tenant_id", "storage_key"],
        unique=True,
    )

    op.execute("ALTER TABLE client_documents ENABLE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE client_documents FORCE ROW LEVEL SECURITY;")
    op.execute(
        """
        CREATE POLICY client_documents_tenant_isolation_policy ON client_documents
        FOR ALL
        USING (tenant_id = current_setting('app.current_tenant_id', true))
        WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));
        """
    )


def downgrade() -> None:
    op.execute(
        "DROP POLICY IF EXISTS client_documents_tenant_isolation_policy "
        "ON client_documents;"
    )
    op.execute("ALTER TABLE client_documents NO FORCE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE client_documents DISABLE ROW LEVEL SECURITY;")
    op.drop_index("ix_client_documents_storage_key", table_name="client_documents")
    op.drop_index("ix_client_documents_tenant_type", table_name="client_documents")
    op.drop_index("ix_client_documents_tenant_lead", table_name="client_documents")
    op.drop_index("ix_client_documents_tenant_id", table_name="client_documents")
    op.drop_table("client_documents")
    op.execute("DROP TYPE IF EXISTS clientdocumenttype")
