"""initial schema (MAX)

Revision ID: 0001_initial
Revises:
Create Date: 2026-07-29
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ── users ─────────────────────────────────────────────────
    op.create_table(
        "users",
        sa.Column("user_id", sa.BigInteger(), primary_key=True),
        sa.Column("username", sa.String(255), nullable=True),
        sa.Column("first_name", sa.String(255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    # ── post_templates ────────────────────────────────────────
    op.create_table(
        "post_templates",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("owner_id", sa.BigInteger(), sa.ForeignKey("users.user_id"), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("media_token", sa.String(500), nullable=True),
        sa.Column("media_type", sa.String(50), nullable=True),
        sa.Column("button_text", sa.String(100), nullable=False, server_default="Участвовать"),
    )

    # ── channels ──────────────────────────────────────────────
    op.create_table(
        "channels",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("chat_id", sa.BigInteger(), nullable=False),
        sa.Column("owner_id", sa.BigInteger(), sa.ForeignKey("users.user_id"), nullable=False),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("username", sa.String(255), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("members_count", sa.Integer(), nullable=True),
        sa.Column("photo_url", sa.String(500), nullable=True),
    )
    op.create_index("ix_channels_chat_id", "channels", ["chat_id"], unique=True)

    # ── giveaways ─────────────────────────────────────────────
    op.create_table(
        "giveaways",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("creator_id", sa.BigInteger(), sa.ForeignKey("users.user_id"), nullable=False),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("template_id", sa.Integer(), sa.ForeignKey("post_templates.id"), nullable=False),
        sa.Column("button_text", sa.String(100), nullable=False, server_default="Участвовать"),
        sa.Column("button_emoji", sa.String(10), nullable=False, server_default="🎁"),
        sa.Column("mascot_id", sa.String(20), nullable=False, server_default="1-duck"),
        sa.Column("sponsor_channel_ids", postgresql.ARRAY(sa.BigInteger()), nullable=False, server_default="{}"),
        sa.Column("publish_channel_ids", postgresql.ARRAY(sa.BigInteger()), nullable=False, server_default="{}"),
        sa.Column("result_channel_ids", postgresql.ARRAY(sa.BigInteger()), nullable=False, server_default="{}"),
        sa.Column("boost_channel_ids", postgresql.ARRAY(sa.BigInteger()), nullable=False, server_default="{}"),
        sa.Column("start_immediately", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("start_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("end_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("winners_count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("use_boosts", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("use_invites", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("max_invites", sa.Integer(), nullable=False, server_default="100"),
        sa.Column("use_captcha", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("status", sa.String(50), nullable=False, server_default="draft"),
        sa.Column("is_deleted", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("post_message_id", sa.String(255), nullable=True),
        sa.Column("post_channel_id", sa.BigInteger(), nullable=True),
    )

    # ── participants ──────────────────────────────────────────
    op.create_table(
        "participants",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("giveaway_id", sa.Integer(), sa.ForeignKey("giveaways.id"), nullable=False),
        sa.Column("user_id", sa.BigInteger(), sa.ForeignKey("users.user_id"), nullable=False),
        sa.Column("referral_code", sa.String(20), nullable=False),
        sa.Column("referred_by", sa.String(20), nullable=True),
        sa.Column("invite_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("has_boosted", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("boost_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_winner", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("joined_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_participants_giveaway_id", "participants", ["giveaway_id"])
    op.create_index("ix_participants_user_id", "participants", ["user_id"])
    op.create_index("ix_participants_referral_code", "participants", ["referral_code"], unique=True)

    # ── channel_events ────────────────────────────────────────
    op.create_table(
        "channel_events",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("channel_id", sa.BigInteger(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("action", sa.String(20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_channel_events_channel_id", "channel_events", ["channel_id"])


def downgrade() -> None:
    op.drop_table("channel_events")
    op.drop_table("participants")
    op.drop_table("giveaways")
    op.drop_index("ix_channels_chat_id", table_name="channels")
    op.drop_table("channels")
    op.drop_table("post_templates")
    op.drop_table("users")