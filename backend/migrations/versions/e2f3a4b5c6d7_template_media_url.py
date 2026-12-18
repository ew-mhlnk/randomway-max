"""post_templates.media_url for long posts with a picture

Revision ID: e2f3a4b5c6d7
Revises: d1e2f3a4b5c6
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'e2f3a4b5c6d7'
down_revision: Union[str, Sequence[str], None] = 'd1e2f3a4b5c6'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('post_templates', sa.Column('media_url', sa.String(length=500), nullable=True))


def downgrade() -> None:
    op.drop_column('post_templates', 'media_url')
