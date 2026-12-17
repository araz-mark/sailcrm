"""Trigram search indexes for the leads and bookings list boxes.

The staff searches use ``ILIKE '%term%'``, which only a trigram GIN index can
serve. Migration ``0002_form_submissions`` covered email, first name and last
name; the list boxes also match practice name, both phone columns, the combined
full name ("First Last") and the booking reference, so those branches fell back
to a sequential scan on every keystroke (and the list page ran that scan twice:
once for the COUNT and once for the page).

``pg_trgm`` lives in the ``extensions`` schema on Supabase, so the schema is
looked up rather than assumed — the same pattern ``0002`` uses.

Revision ID: 0017_crm_list_search_indexes
Revises: 0016_calendly_sync
Create Date: 2026-12-17
"""

from alembic import op

# Plain assignments, never annotations: libs/db/migration_graph.py parses this
# file with ast and only reads ast.Assign nodes.
revision = "0017_crm_list_search_indexes"
down_revision = "0016_calendly_sync"
branch_labels = None
depends_on = None

_INDEXES = (
    "ix_form_submissions_practice_name_trgm",
    "ix_form_submissions_telephone_trgm",
    "ix_form_submissions_telephone_raw_trgm",
    "ix_form_submissions_full_name_trgm",
    "ix_bookings_booking_ref_trgm",
)


def upgrade() -> None:
    op.execute(
        """
        DO $$
        DECLARE
            trgm_schema text;
        BEGIN
            SELECT n.nspname INTO trgm_schema
            FROM pg_extension e
            JOIN pg_namespace n ON n.oid = e.extnamespace
            WHERE e.extname = 'pg_trgm';

            IF trgm_schema IS NULL THEN
                RAISE EXCEPTION 'pg_trgm is required for the CRM list search indexes';
            END IF;

            EXECUTE format(
                'CREATE INDEX ix_form_submissions_practice_name_trgm '
                'ON form_submissions USING gin (practice_name %I.gin_trgm_ops)',
                trgm_schema
            );
            EXECUTE format(
                'CREATE INDEX ix_form_submissions_telephone_trgm '
                'ON form_submissions USING gin (telephone %I.gin_trgm_ops)',
                trgm_schema
            );
            EXECUTE format(
                'CREATE INDEX ix_form_submissions_telephone_raw_trgm '
                'ON form_submissions USING gin (telephone_raw %I.gin_trgm_ops)',
                trgm_schema
            );
            -- Matches the list query's (first_name || ' ' || last_name) predicate,
            -- so a pasted full name is served by the index too.
            EXECUTE format(
                'CREATE INDEX ix_form_submissions_full_name_trgm '
                'ON form_submissions USING gin '
                '((first_name || '' '' || last_name) %I.gin_trgm_ops)',
                trgm_schema
            );
            EXECUTE format(
                'CREATE INDEX ix_bookings_booking_ref_trgm '
                'ON bookings USING gin (booking_ref %I.gin_trgm_ops)',
                trgm_schema
            );
        END
        $$;
        """
    )


def downgrade() -> None:
    for name in reversed(_INDEXES):
        op.execute(f"DROP INDEX IF EXISTS {name}")
