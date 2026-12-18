"""Места победителей: participants.winner_place

Revision ID: b8c9d0e1f2a3
Revises: f3a4b5c6d7e8
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'b8c9d0e1f2a3'
down_revision: Union[str, Sequence[str], None] = 'f3a4b5c6d7e8'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('participants', sa.Column('winner_place', sa.Integer(), nullable=True))
    # Уже подведённые итоги: нумеруем победителей по порядку, как они и показывались
    op.execute("""
        UPDATE participants p SET winner_place = n.rn
        FROM (
            SELECT id, ROW_NUMBER() OVER (PARTITION BY giveaway_id ORDER BY id) AS rn
            FROM participants WHERE is_winner = TRUE
        ) n
        WHERE p.id = n.id
    """)
    op.create_unique_constraint('uq_participant_giveaway_place', 'participants',
                                ['giveaway_id', 'winner_place'])


def downgrade() -> None:
    op.drop_constraint('uq_participant_giveaway_place', 'participants', type_='unique')
    op.drop_column('participants', 'winner_place')
