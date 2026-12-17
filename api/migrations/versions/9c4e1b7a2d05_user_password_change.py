"""users: must choose a new password after an admin set it; usernames compared in lower case

Revision ID: 9c4e1b7a2d05
Revises: 3f8a2c71d9e4
Create Date: 2026-11-03 19:00:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = '9c4e1b7a2d05'
down_revision = '3f8a2c71d9e4'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('users', sa.Column('must_change_password', sa.Boolean(), server_default=sa.false(), nullable=False))
    op.execute("UPDATE users SET username = lower(username)")
    op.create_index('ix_users_username_lower', 'users', [sa.text('lower(username)')], unique=True)


def downgrade() -> None:
    op.drop_index('ix_users_username_lower', table_name='users')
    op.drop_column('users', 'must_change_password')
