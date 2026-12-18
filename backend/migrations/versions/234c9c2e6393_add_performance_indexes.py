"""add_performance_indexes

Revision ID: 234c9c2e6393
Revises: ac13614cf7b2
Create Date: 2026-04-14 22:16:05.721992

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '234c9c2e6393'
down_revision: Union[str, Sequence[str], None] = 'ac13614cf7b2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Индекс для быстрого поиска участника в конкретном розыгрыше
    op.create_index('ix_participants_user_giveaway', 'participants', ['user_id', 'giveaway_id'])
    
    # Индекс для быстрого поиска активных розыгрышей
    op.create_index('ix_giveaways_status_id', 'giveaways', ['status', 'id'])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_participants_user_giveaway', table_name='participants')
    op.drop_index('ix_giveaways_status_id', table_name='giveaways')