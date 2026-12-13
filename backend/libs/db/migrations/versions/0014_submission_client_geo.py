"""Store the city an enquiry arrived from, resolved from the caller's IP.

The public forms ask for a name, an email and a message, so "where is this lead
from" was unanswerable: the drawer showed a salted IP hash and a user agent.
Intake now resolves the visitor's city once, at submit time, and keeps it beside
the rest of the machine context:

* ``client_city`` — the city name the lookup returned ("Manchester").
* ``client_region`` — the region/subdivision ("England").
* ``client_country_code`` — ISO 3166-1 alpha-2 ("GB").
* ``client_geo_source`` — which source answered, ``cloudflare`` (the proxy's own
  headers) or ``lookup`` (the HTTPS provider), so a NULL is explainable later.

All four are nullable on purpose. A private address (local development), a
throttled provider, a stripped proxy header or ``GEOIP_ENABLED=false`` all store
NULL, and the enquiry is still accepted: a location is enrichment, never a
precondition. The raw address is still never stored — only its salted hash.

They live on the immutable submission rather than on ``leads`` because
``leads.city`` is the staff-editable address of the business, and machine-derived
data must not be mixed with a correction staff typed.

Revision ID: 0014_submission_client_geo
Revises: 0013_staff_notifications
Create Date: 2026-12-14
"""

from alembic import op
import sqlalchemy as sa

# Plain assignments, never annotations: libs/db/migration_graph.py parses this
# file with ast and only reads ast.Assign nodes.
revision = "0014_submission_client_geo"
down_revision = "0013_staff_notifications"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "form_submissions",
        sa.Column("client_city", sa.String(length=120), nullable=True),
    )
    op.add_column(
        "form_submissions",
        sa.Column("client_region", sa.String(length=120), nullable=True),
    )
    op.add_column(
        "form_submissions",
        sa.Column("client_country_code", sa.String(length=2), nullable=True),
    )
    op.add_column(
        "form_submissions",
        sa.Column("client_geo_source", sa.String(length=20), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("form_submissions", "client_geo_source")
    op.drop_column("form_submissions", "client_country_code")
    op.drop_column("form_submissions", "client_region")
    op.drop_column("form_submissions", "client_city")
