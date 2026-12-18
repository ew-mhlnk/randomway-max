"""unique participant, giveaway_posts, finalize_started_at, channel invite_link

Revision ID: d1e2f3a4b5c6
Revises: c1d2e3f4a5b6
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'd1e2f3a4b5c6'
down_revision: Union[str, Sequence[str], None] = 'c1d2e3f4a5b6'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Убираем возможные дубли участников (оставляем самую раннюю запись),
    # иначе уникальный индекс не создастся.
    op.execute("""
        DELETE FROM participants p
        USING participants q
        WHERE p.giveaway_id = q.giveaway_id
          AND p.user_id = q.user_id
          AND p.id > q.id
    """)
    op.create_unique_constraint(
        'uq_participant_giveaway_user', 'participants', ['giveaway_id', 'user_id'])

    op.create_table(
        'giveaway_posts',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('giveaway_id', sa.Integer(), nullable=False),
        sa.Column('chat_id', sa.BigInteger(), nullable=False),
        sa.Column('message_id', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['giveaway_id'], ['giveaways.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('giveaway_id', 'chat_id', name='uq_giveaway_post_chat'),
    )
    op.create_index('ix_giveaway_posts_giveaway_id', 'giveaway_posts', ['giveaway_id'])

    # Переносим уже опубликованные посты (раньше хранился только первый)
    op.execute("""
        INSERT INTO giveaway_posts (giveaway_id, chat_id, message_id)
        SELECT id, post_channel_id, post_message_id FROM giveaways
        WHERE post_channel_id IS NOT NULL AND post_message_id IS NOT NULL
    """)

    op.add_column('giveaways', sa.Column(
        'finalize_started_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('channels', sa.Column('invite_link', sa.String(length=255), nullable=True))


def downgrade() -> None:
    op.drop_column('channels', 'invite_link')
    op.drop_column('giveaways', 'finalize_started_at')
    op.drop_index('ix_giveaway_posts_giveaway_id', table_name='giveaway_posts')
    op.drop_table('giveaway_posts')
    op.drop_constraint('uq_participant_giveaway_user', 'participants', type_='unique')
