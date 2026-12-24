"""series, change log, 'unscheduled' events (nullable date), season column, carried-from link

Upgrades a LIVE 1.0.0 database: existing events keep their data; `season` is back-filled from the date.

Revision ID: 0002
Revises: 0001
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

JSONT = sa.JSON().with_variant(JSONB(), "postgresql")
NOW = sa.func.now()


def upgrade():
    op.create_table(
        "series",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(300), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("cats", JSONT, nullable=False),
        sa.Column("rule", sa.String(24), nullable=False),
        sa.Column("params", JSONT, nullable=False),
        sa.Column("active", sa.Boolean, nullable=False),
        sa.Column("note", sa.Text, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False))
    op.create_table(
        "change_log",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.Column("username", sa.String(80)),
        sa.Column("action", sa.String(24), nullable=False),
        sa.Column("object_type", sa.String(12), nullable=False),
        sa.Column("object_id", sa.Integer, nullable=False),
        sa.Column("before", JSONT),
        sa.Column("after", JSONT),
        sa.Column("batch_id", sa.String(36)),
        sa.Column("summary", sa.String(400), nullable=False),
        sa.Column("undone", sa.Boolean, nullable=False),
        sa.Column("reverts_id", sa.Integer))
    op.create_index("ix_change_log_at", "change_log", ["at"])
    op.create_index("ix_change_log_batch_id", "change_log", ["batch_id"])

    with op.batch_alter_table("events") as b:
        b.add_column(sa.Column("season", sa.Integer, nullable=True))
        b.add_column(sa.Column("series_id", sa.Integer, nullable=True))
        b.add_column(sa.Column("carried_from_id", sa.Integer, nullable=True))
    op.execute("UPDATE events SET season = EXTRACT(YEAR FROM date)::int")
    with op.batch_alter_table("events") as b:
        b.alter_column("season", existing_type=sa.Integer, nullable=False)
        b.alter_column("date", existing_type=sa.Date, nullable=True)
        b.create_foreign_key("fk_events_series", "series", ["series_id"], ["id"], ondelete="SET NULL")
        b.create_foreign_key("fk_events_carried_from", "events", ["carried_from_id"], ["id"], ondelete="SET NULL")
    op.create_index("ix_events_season", "events", ["season"])
    op.create_index("ix_events_series_id", "events", ["series_id"])
    op.create_index("ix_events_carried_from_id", "events", ["carried_from_id"])


def downgrade():
    op.drop_index("ix_events_carried_from_id", "events")
    op.drop_index("ix_events_series_id", "events")
    op.drop_index("ix_events_season", "events")
    op.execute("DELETE FROM events WHERE date IS NULL")
    with op.batch_alter_table("events") as b:
        b.drop_constraint("fk_events_carried_from", type_="foreignkey")
        b.drop_constraint("fk_events_series", type_="foreignkey")
        b.alter_column("date", existing_type=sa.Date, nullable=False)
        b.drop_column("carried_from_id")
        b.drop_column("series_id")
        b.drop_column("season")
    op.drop_table("change_log")
    op.drop_table("series")
