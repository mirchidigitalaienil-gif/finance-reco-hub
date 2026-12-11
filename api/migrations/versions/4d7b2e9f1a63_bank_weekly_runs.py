"""bank weekly runs: period key up to a date, period start, files re-run after a reset

Revision ID: 4d7b2e9f1a63
Revises: 9c4e1b7a2d05
Create Date: 2026-12-11 18:00:00
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '4d7b2e9f1a63'
down_revision = '9c4e1b7a2d05'
branch_labels = None
depends_on = None

JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql')


def upgrade() -> None:
    op.alter_column('bank_runs', 'month', type_=sa.String(length=10), existing_type=sa.String(length=7),
                    existing_nullable=False)
    op.add_column('bank_runs', sa.Column('period_start', sa.String(length=10), nullable=True))
    op.add_column('bank_runs', sa.Column('extra_uploads', JSON, nullable=False, server_default='[]'))
    op.alter_column('bank_open_items', 'origin_month', type_=sa.String(length=10), existing_type=sa.String(length=7),
                    existing_nullable=False)
    op.alter_column('bank_open_items', 'cleared_month', type_=sa.String(length=10), existing_type=sa.String(length=7),
                    existing_nullable=True)


def downgrade() -> None:
    op.alter_column('bank_open_items', 'cleared_month', type_=sa.String(length=7), existing_type=sa.String(length=10),
                    existing_nullable=True)
    op.alter_column('bank_open_items', 'origin_month', type_=sa.String(length=7), existing_type=sa.String(length=10),
                    existing_nullable=False)
    op.drop_column('bank_runs', 'extra_uploads')
    op.drop_column('bank_runs', 'period_start')
    op.alter_column('bank_runs', 'month', type_=sa.String(length=7), existing_type=sa.String(length=10),
                    existing_nullable=False)
