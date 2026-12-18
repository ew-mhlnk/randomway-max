"""MAX: id сообщений — строки (mid), вложения поста — JSON-список токенов

Revision ID: f3a4b5c6d7e8
Revises: a7b8c9d0e1f2
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'f3a4b5c6d7e8'
down_revision: Union[str, Sequence[str], None] = 'a7b8c9d0e1f2'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column('giveaway_posts', 'message_id', type_=sa.String(100),
                    existing_type=sa.Integer(), postgresql_using='message_id::text')
    op.alter_column('giveaways', 'post_message_id', type_=sa.String(100),
                    existing_type=sa.Integer(), existing_nullable=True,
                    postgresql_using='post_message_id::text')
    op.alter_column('post_templates', 'media_id', type_=sa.Text(),
                    existing_type=sa.String(255), existing_nullable=True)


def downgrade() -> None:
    op.alter_column('post_templates', 'media_id', type_=sa.String(255),
                    existing_type=sa.Text(), existing_nullable=True)
    op.alter_column('giveaways', 'post_message_id', type_=sa.Integer(),
                    existing_type=sa.String(100), existing_nullable=True,
                    postgresql_using='NULL')
    op.alter_column('giveaway_posts', 'message_id', type_=sa.Integer(),
                    existing_type=sa.String(100), postgresql_using='0')
