"""initial schema: users, calendars, events, placements, imports, drafts, versions

Revision ID: 0001
Revises:
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

JSONT = sa.JSON().with_variant(JSONB(), "postgresql")
NOW = sa.func.now()


def upgrade():
    op.create_table(
        "users",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("username", sa.String(80), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(300), nullable=False),
        sa.Column("is_admin", sa.Boolean, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False))
    op.create_table(
        "calendars",
        sa.Column("key", sa.String(20), primary_key=True),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("short_name", sa.String(40), nullable=False),
        sa.Column("position", sa.Integer, nullable=False),
        sa.Column("config", JSONT, nullable=False))
    op.create_table(
        "imports",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("year", sa.Integer, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.Column("created_by", sa.String(80)),
        sa.Column("options", JSONT, nullable=False),
        sa.Column("report", JSONT, nullable=False),
        sa.Column("events_created", sa.Integer, nullable=False),
        sa.Column("replaced_events", sa.Integer, nullable=False))
    op.create_table(
        "import_drafts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("payload", JSONT, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.Column("created_by", sa.String(80)))
    op.create_table(
        "events",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(300), nullable=False),
        sa.Column("date", sa.Date, nullable=False),
        sa.Column("end_date", sa.Date),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("cats", JSONT, nullable=False),
        sa.Column("tags", JSONT, nullable=False),
        sa.Column("sort_order", sa.Integer, nullable=False),
        sa.Column("order_by_cal", JSONT, nullable=False),
        sa.Column("grp", sa.String(60), nullable=False),
        sa.Column("legacy_name", sa.String(300), nullable=False),
        sa.Column("show_date", sa.Boolean, nullable=False),
        sa.Column("note", sa.Text, nullable=False),
        sa.Column("import_id", sa.Integer, sa.ForeignKey("imports.id", ondelete="SET NULL")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False))
    op.create_index("ix_events_date", "events", ["date"])
    op.create_index("ix_events_kind", "events", ["kind"])
    op.create_table(
        "placements",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("event_id", sa.Integer, sa.ForeignKey("events.id", ondelete="CASCADE"), nullable=False),
        sa.Column("calendar_key", sa.String(20), sa.ForeignKey("calendars.key", ondelete="CASCADE"), nullable=False),
        sa.Column("seq", sa.Integer, nullable=False),
        sa.Column("visible", sa.Boolean, nullable=False),
        sa.Column("cats", JSONT),
        sa.Column("style", sa.String(20)),
        sa.Column("level", sa.String(12)),
        sa.Column("tags", JSONT),
        sa.Column("name", sa.String(300)))
    op.create_index("ix_placements_event_id", "placements", ["event_id"])
    op.create_table(
        "calendar_versions",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("calendar_key", sa.String(20), sa.ForeignKey("calendars.key", ondelete="CASCADE"), nullable=False),
        sa.Column("year", sa.Integer, nullable=False),
        sa.Column("label", sa.String(60), nullable=False),
        sa.Column("date_str", sa.String(20), nullable=False),
        sa.Column("options", JSONT, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.Column("created_by", sa.String(80)),
        sa.Column("pdf", sa.LargeBinary, nullable=False),
        sa.Column("html", sa.Text, nullable=False),
        sa.Column("event_count", sa.Integer, nullable=False),
        sa.Column("warning_count", sa.Integer, nullable=False),
        sa.Column("share_token", sa.String(64), unique=True))
    op.create_index("ix_versions_cal_year", "calendar_versions", ["calendar_key", "year"])


def downgrade():
    for t in ("calendar_versions", "placements", "events", "import_drafts", "imports", "calendars", "users"):
        op.drop_table(t)
