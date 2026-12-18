"""add is_deleted to giveaways (soft delete)

Revision ID: c1d2e3f4a5b6
Revises: 234c9c2e6393
Create Date: 2026-06-11 10:00:00.000000
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = 'c1d2e3f4a5b6'
down_revision: Union[str, Sequence[str], None] = '234c9c2e6393'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('giveaways',
        sa.Column('is_deleted', sa.Boolean(), server_default='false', nullable=False))


def downgrade() -> None:
    op.drop_column('giveaways', 'is_deleted')