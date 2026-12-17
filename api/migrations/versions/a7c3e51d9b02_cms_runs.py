"""saved Bank/SAP vs CMS reconciliation runs

Revision ID: a7c3e51d9b02
Revises: 9c4e1b7a2d05
Create Date: 2026-12-17 15:00:00.000000
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = 'a7c3e51d9b02'
down_revision = '9c4e1b7a2d05'
branch_labels = None
depends_on = None

JSONT = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql')


def upgrade() -> None:
    op.create_table(
        'cms_runs',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('mode', sa.String(length=8), nullable=False),
        sa.Column('folder', sa.String(length=64), nullable=False),
        sa.Column('date_from', sa.String(length=10), nullable=True),
        sa.Column('date_to', sa.String(length=10), nullable=True),
        sa.Column('counts', JSONT, nullable=False),
        sa.Column('warnings', JSONT, nullable=False),
        sa.Column('config', JSONT, nullable=False),
        sa.Column('cms_files', JSONT, nullable=False),
        sa.Column('other_files', JSONT, nullable=False),
        sa.Column('created_by', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['created_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_cms_runs_created_at', 'cms_runs', ['created_at'])


def downgrade() -> None:
    op.drop_index('ix_cms_runs_created_at', table_name='cms_runs')
    op.drop_table('cms_runs')
