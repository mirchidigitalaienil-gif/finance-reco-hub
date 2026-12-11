"""revenue stage 2: the month's PTOC report on each run

Revision ID: 5c1e7a9d2b40
Revises: e52f10b35f33
Create Date: 2026-10-22 18:30:00
"""
from alembic import op
import sqlalchemy as sa

revision = '5c1e7a9d2b40'
down_revision = 'e52f10b35f33'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('stage2_runs', sa.Column('ptoc_upload_id', sa.Integer(), nullable=True))
    op.create_foreign_key('stage2_runs_ptoc_upload_id_fkey', 'stage2_runs', 'uploads', ['ptoc_upload_id'], ['id'])


def downgrade() -> None:
    op.drop_constraint('stage2_runs_ptoc_upload_id_fkey', 'stage2_runs', type_='foreignkey')
    op.drop_column('stage2_runs', 'ptoc_upload_id')
