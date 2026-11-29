"""user_overrides: every live-model input (researcher sliders, v3.7) + the zone's latitude

Additive and nullable: existing rows keep their six legacy feature columns and stay valid.
`inputs` holds {model input: value} for all inputs the live model uses; `lat` is the zone point
the live model needs for its region x month base rate and regional percentile.

Revision ID: b5c6d7e8f9a0
Revises: a4b5c6d7e8f9
Create Date: 2026-11-29
"""
from alembic import op


revision = 'b5c6d7e8f9a0'
down_revision = 'a4b5c6d7e8f9'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE user_overrides ADD COLUMN IF NOT EXISTS inputs JSON")
    op.execute("ALTER TABLE user_overrides ADD COLUMN IF NOT EXISTS lat DOUBLE PRECISION")


def downgrade():
    op.execute("ALTER TABLE user_overrides DROP COLUMN IF EXISTS lat")
    op.execute("ALTER TABLE user_overrides DROP COLUMN IF EXISTS inputs")
