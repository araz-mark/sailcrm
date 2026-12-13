"""Store the reCAPTCHA verdict on the submission, and why it was spam.

Intake has always scored every form with reCAPTCHA v3, but the answer only ever
reached staff as prose inside ``payload``. That is enough to render one drawer
and useless for the two questions asked later: "how many low-score leads did we
receive this week" and "why was this lead filed under spam".

So the verdict becomes columns:

* ``recaptcha_score`` — Google's v3 score (0.0-1.0), NULL when Google was never
  asked. NULL is *unscored*, which must never be confused with a score of zero.
* ``recaptcha_verified`` — the accept/reject decision, also NULL when unscored.
* ``recaptcha_reason`` — the short slug behind it ("verified", "low-score",
  "action-mismatch", "missing-token", Google's error codes).
* ``recaptcha_hostname`` — the host Google says the token was solved on, so a
  token replayed from another domain is visible before a lead is deleted.
* ``spam_signals`` — the slugs (``honeypot``, ``too-fast``, ``low-score``, …)
  that filed the lead under the spam stage, so the list can badge a row and the
  drawer can explain it without joining back to the raw payload.

Existing rows are backfilled from ``payload->'recaptcha'``, which is where the
same verdict has been written since intake started scoring; anything already
filed as spam keeps a label instead of reading as clean.

Revision ID: 0012_recaptcha_evidence
Revises: 0011_booking_tracking
Create Date: 2026-12-13
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# Plain assignments, never annotations: libs/db/migration_graph.py parses this
# file with ast and only reads ast.Assign nodes.
revision = "0012_recaptcha_evidence"
down_revision = "0011_booking_tracking"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "form_submissions", sa.Column("recaptcha_score", sa.Float(), nullable=True)
    )
    op.add_column(
        "form_submissions", sa.Column("recaptcha_verified", sa.Boolean(), nullable=True)
    )
    op.add_column(
        "form_submissions",
        sa.Column("recaptcha_reason", sa.String(length=60), nullable=True),
    )
    op.add_column(
        "form_submissions",
        sa.Column("recaptcha_hostname", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "form_submissions",
        sa.Column(
            "spam_signals",
            postgresql.ARRAY(sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::text[]"),
        ),
    )

    # Backfill the verdict that has always been kept in the payload. ``#>>``
    # reads a JSON scalar as text, so a missing key (it is only written when the
    # value existed) comes back NULL rather than as the string "None".
    op.execute(
        """
        UPDATE form_submissions
        SET recaptcha_score = NULLIF(payload #>> '{recaptcha,score}', '')::double precision,
            recaptcha_reason = NULLIF(payload #>> '{recaptcha,reason}', ''),
            recaptcha_hostname = NULLIF(payload #>> '{recaptcha,hostname}', ''),
            recaptcha_verified = CASE
                WHEN payload #>> '{recaptcha,verified}' IS NULL THEN NULL
                WHEN COALESCE((payload #>> '{recaptcha,skipped}')::boolean, false)
                  OR COALESCE((payload #>> '{recaptcha,unavailable}')::boolean, false)
                    THEN NULL
                ELSE (payload #>> '{recaptcha,verified}')::boolean
            END
        WHERE payload ? 'recaptcha'
        """
    )

    # The two visitor-side signals are already columns, so their label is exact
    # for old rows. A low reCAPTCHA score cannot be backfilled into
    # ``spam_signals`` without re-reading every payload, and the stage already
    # says "spam" for those leads, which is what the badge keys on.
    op.execute(
        """
        UPDATE form_submissions
        SET spam_signals = ARRAY_REMOVE(ARRAY[
                CASE WHEN honeypot_filled THEN 'honeypot' END,
                CASE
                    WHEN submitted_in_ms IS NOT NULL AND submitted_in_ms < 1200
                        THEN 'too-fast'
                END
            ], NULL)
        WHERE spam_signals = '{}'::text[]
        """
    )


def downgrade() -> None:
    op.drop_column("form_submissions", "spam_signals")
    op.drop_column("form_submissions", "recaptcha_hostname")
    op.drop_column("form_submissions", "recaptcha_reason")
    op.drop_column("form_submissions", "recaptcha_verified")
    op.drop_column("form_submissions", "recaptcha_score")
