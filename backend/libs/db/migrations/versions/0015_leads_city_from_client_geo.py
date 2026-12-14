"""Seed ``leads.city`` from the visitor city already resolved at intake.

``0014_submission_client_geo`` started storing the visitor's city on the
immutable submission (``form_submissions.client_city``) and left it out of
``leads.city``. Intake now seeds ``leads.city`` at creation and an edit fills an
empty one, so leads captured since then already carry it. This revision brings
the rows created before that in line: where the lead has no city and its
submission resolved one, the city is copied across. A city staff already typed
is never touched.

Revision ID: 0015_leads_city_from_client_geo
Revises: 0014_submission_client_geo
Create Date: 2026-12-14
"""

from alembic import op

# Plain assignments, never annotations: libs/db/migration_graph.py parses this
# file with ast and only reads ast.Assign nodes.
revision = "0015_leads_city_from_client_geo"
down_revision = "0014_submission_client_geo"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        UPDATE leads AS l
        SET city = btrim(fs.client_city)
        FROM form_submissions AS fs
        WHERE fs.id = l.submission_id
          AND (l.city IS NULL OR btrim(l.city) = '')
          AND fs.client_city IS NOT NULL
          AND btrim(fs.client_city) <> ''
        """
    )


def downgrade() -> None:
    # One-way data backfill: clearing these values would also erase a city staff
    # kept or edited to the same text, so the downgrade leaves leads.city alone.
    pass
