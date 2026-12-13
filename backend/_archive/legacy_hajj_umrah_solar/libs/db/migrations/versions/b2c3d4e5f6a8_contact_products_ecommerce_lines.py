"""Let a quoted lead line come from the shop (ecommerce) catalogue.

Revision ID: b2c3d4e5f6a8
Revises: a1b2c3d4e5f7
Create Date: 2026-11-14

A lead may quote the tenant's shop catalogue next to the solar one: the form's
"Product type" select gained ``ecommerce`` and its picker reads
``ecommerce_products``. Those rows are not ``products`` rows, so
``contact_products.product_id`` - which references ``products.id`` - cannot
carry their id without failing the foreign key.

``ecommerce_product_id`` is therefore its own nullable column, set only on
``product_type = 'ecommerce'`` lines. Both references are ``ON DELETE SET NULL``
and the line keeps its own name/quantity/price, so deleting a catalogue row
still leaves the quote reading the way it was captured.

The type CHECK is rebuilt to accept the new group, keeping the six existing
values as they were. ``ContactProductType`` in the contacts service and
``CONTACT_PRODUCT_TYPES`` in the browser must stay in step with it.
"""

from alembic import op


revision = "b2c3d4e5f6a8"
down_revision = "a1b2c3d4e5f7"
branch_labels = None
depends_on = None


# The accepted groups before and after this revision. ``ecommerce`` is inserted
# before ``custom`` so the free-typed line stays last, as the form orders it.
_OLD_PRODUCT_TYPES = ("panels", "inverters", "batteries", "services", "packages", "custom")
_NEW_PRODUCT_TYPES = (
    "panels",
    "inverters",
    "batteries",
    "services",
    "packages",
    "ecommerce",
    "custom",
)


def _in_list(column: str, values: tuple[str, ...]) -> str:
    """Render the ``IN (...)`` list the two CHECK constraints use."""
    rendered = ", ".join(f"'{value}'" for value in values)
    return f"{column} IN ({rendered})"


def upgrade() -> None:
    op.execute("ALTER TABLE contact_products ADD COLUMN ecommerce_product_id uuid NULL;")
    op.execute(
        """
        COMMENT ON COLUMN contact_products.ecommerce_product_id
        IS 'Shop product the line was copied from; null on every other line.';
        """
    )
    op.execute(
        """
        ALTER TABLE contact_products
        ADD CONSTRAINT fk_contact_products_ecommerce_product
        FOREIGN KEY (ecommerce_product_id) REFERENCES ecommerce_products (id)
        ON DELETE SET NULL;
        """
    )

    op.execute("ALTER TABLE contact_products DROP CONSTRAINT ck_contact_products_type;")
    op.execute(
        f"""
        ALTER TABLE contact_products
        ADD CONSTRAINT ck_contact_products_type CHECK (
            {_in_list("product_type", _NEW_PRODUCT_TYPES)}
        );
        """
    )
    # A line points at one catalogue or the other: the picker that offered the
    # product decides which column carries its id, and a solar line can never
    # hold a shop-product reference.
    op.execute(
        """
        ALTER TABLE contact_products
        ADD CONSTRAINT ck_contact_products_ecommerce_type CHECK (
            ecommerce_product_id IS NULL OR product_type = 'ecommerce'
        );
        """
    )

    op.execute(
        """
        CREATE INDEX ix_contact_products_tenant_ecommerce_product
        ON contact_products (tenant_id, ecommerce_product_id)
        WHERE ecommerce_product_id IS NOT NULL;
        """
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_contact_products_tenant_ecommerce_product;")
    op.execute(
        "ALTER TABLE contact_products DROP CONSTRAINT ck_contact_products_ecommerce_type;"
    )
    op.execute("ALTER TABLE contact_products DROP CONSTRAINT ck_contact_products_type;")
    # Shop lines would violate the narrowed list, so they are filed as typed
    # lines before it is re-applied; their amounts and names are left alone.
    op.execute(
        """
        UPDATE contact_products
        SET product_type = 'custom'
        WHERE product_type = 'ecommerce';
        """
    )
    op.execute(
        f"""
        ALTER TABLE contact_products
        ADD CONSTRAINT ck_contact_products_type CHECK (
            {_in_list("product_type", _OLD_PRODUCT_TYPES)}
        );
        """
    )
    op.execute(
        "ALTER TABLE contact_products DROP CONSTRAINT fk_contact_products_ecommerce_product;"
    )
    op.execute("ALTER TABLE contact_products DROP COLUMN ecommerce_product_id;")