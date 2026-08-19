"""Taste profiles gain a provenance.

Until now a `taste_profiles` row could only come from onboarding, so "has a
profile" and "told us what they like" were the same statement. Deriving a
profile from behaviour breaks that equivalence, and the difference matters in
three places:

- the drift clamp (§F5) treats `explicit_vector` as an anchor the user chose;
  an inferred anchor is a guess and must not be defended as if it were stated
- `PUT /v1/users/me/taste` overwrites a derived profile without hesitation, but
  must never silently discard answers a user actually gave
- the feed should be able to say *why* it thinks what it thinks, and "based on
  what you have been saving" is a different claim from "based on your answers"

`signal_count` records how much behaviour a derived profile rests on, so a
profile built from two opens is distinguishable from one built from forty
saves without recounting the events.

Revision ID: 0004
Revises: 0003
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # server_default 'explicit' rather than NULL: every row that exists when
    # this runs came from onboarding, so backfilling any other value would be a
    # lie about rows already in the table.
    op.add_column(
        "taste_profiles",
        sa.Column(
            "source",
            sa.Text(),
            nullable=False,
            server_default=sa.text("'explicit'"),
            comment="explicit = the user answered onboarding; implicit = derived from behaviour",
        ),
    )
    op.add_column(
        "taste_profiles",
        sa.Column(
            "signal_count",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
            comment="Engagement events an implicit profile was derived from; 0 for explicit",
        ),
    )
    op.create_check_constraint(
        "taste_profile_source_enum",
        "taste_profiles",
        "source IN ('explicit', 'implicit')",
    )
    # The nightly job selects implicit profiles due a rebuild. Partial, because
    # explicit profiles are never rebuilt from behaviour and would otherwise
    # dominate the index.
    op.create_index(
        "ix_taste_profiles_implicit_nudged",
        "taste_profiles",
        ["last_nudged_at"],
        postgresql_where=sa.text("source = 'implicit'"),
    )


def downgrade() -> None:
    op.drop_index("ix_taste_profiles_implicit_nudged", table_name="taste_profiles")
    op.drop_constraint("taste_profile_source_enum", "taste_profiles", type_="check")
    op.drop_column("taste_profiles", "signal_count")
    op.drop_column("taste_profiles", "source")
