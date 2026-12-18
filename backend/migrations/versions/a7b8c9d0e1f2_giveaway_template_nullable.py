"""giveaways.template_id nullable (posts can be deleted after the giveaway is finished)

Revision ID: a7b8c9d0e1f2
Revises: e2f3a4b5c6d7
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'a7b8c9d0e1f2'
down_revision: Union[str, Sequence[str], None] = 'e2f3a4b5c6d7'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column('giveaways', 'template_id', existing_type=sa.Integer(), nullable=True)


def downgrade() -> None:
    op.alter_column('giveaways', 'template_id', existing_type=sa.Integer(), nullable=False)
