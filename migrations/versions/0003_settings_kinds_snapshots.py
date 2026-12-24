"""editable competition types, custom calendars, version snapshots, seasons an event is skipped in

Upgrades a LIVE 1.2.0 database: calendars, events and saved versions keep their data.

Revision ID: 0003
Revises: 0002
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

JSONT = sa.JSON().with_variant(JSONB(), "postgresql")


def upgrade():
    op.create_table(
        "event_kinds",
        sa.Column("key", sa.String(20), primary_key=True),
        sa.Column("label", sa.String(80), nullable=False),
        sa.Column("color", sa.String(9), nullable=False),
        sa.Column("position", sa.Integer, nullable=False),
        sa.Column("builtin", sa.Boolean, nullable=False))

    op.add_column("calendars", sa.Column("accent", sa.String(9), server_default="#1b2540", nullable=False))
    op.add_column("calendars", sa.Column("builtin", sa.Boolean, server_default=sa.false(), nullable=False))
    op.execute("UPDATE calendars SET builtin = true WHERE key IN ('ksju', 'csju', 'jcpl')")
    for key, color in (("ksju", "#e46c0a"), ("csju", "#92d050"), ("jcpl", "#ffc000")):
        op.execute(f"UPDATE calendars SET accent = '{color}' WHERE key = '{key}'")

    op.add_column("events", sa.Column("skipped_seasons", JSONT, server_default="[]", nullable=False))
    op.add_column("change_log", sa.Column("object_key", sa.String(40), nullable=True))
    op.add_column("calendar_versions", sa.Column("snapshot", JSONT, nullable=True))
    op.add_column("calendar_versions", sa.Column("changes", JSONT, nullable=True))


def downgrade():
    op.drop_column("calendar_versions", "changes")
    op.drop_column("calendar_versions", "snapshot")
    op.execute("DELETE FROM change_log WHERE object_type NOT IN ('event', 'series')")
    op.drop_column("change_log", "object_key")
    op.drop_column("events", "skipped_seasons")
    op.drop_column("calendars", "builtin")
    op.drop_column("calendars", "accent")
    op.drop_table("event_kinds")
