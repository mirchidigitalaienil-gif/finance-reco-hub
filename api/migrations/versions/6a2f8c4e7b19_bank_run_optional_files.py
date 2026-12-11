"""bank runs: one side's file may be deleted

Revision ID: 6a2f8c4e7b19
Revises: 4d7b2e9f1a63
Create Date: 2026-12-11 20:00:00
"""
from alembic import op
import sqlalchemy as sa

revision = '6a2f8c4e7b19'
down_revision = '4d7b2e9f1a63'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column('bank_runs', 'sap_upload_id', existing_type=sa.Integer(), nullable=True)
    op.alter_column('bank_runs', 'bank_upload_id', existing_type=sa.Integer(), nullable=True)


def downgrade() -> None:
    op.alter_column('bank_runs', 'bank_upload_id', existing_type=sa.Integer(), nullable=False)
    op.alter_column('bank_runs', 'sap_upload_id', existing_type=sa.Integer(), nullable=False)
