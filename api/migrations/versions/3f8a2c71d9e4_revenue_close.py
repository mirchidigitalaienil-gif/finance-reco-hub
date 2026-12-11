"""revenue close: stages 1-3 as one monthly flow

Revision ID: 3f8a2c71d9e4
Revises: ecf7050b89f8
Create Date: 2026-10-29 11:20:00.000000
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '3f8a2c71d9e4'
down_revision = 'ecf7050b89f8'
branch_labels = None
depends_on = None

JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql')


def upgrade() -> None:
    op.create_table('revenue_closes',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('month', sa.String(length=6), nullable=False),
    sa.Column('obr_upload_id', sa.Integer(), nullable=True),
    sa.Column('emsis_upload_id', sa.Integer(), nullable=True),
    sa.Column('sap_upload_id', sa.Integer(), nullable=True),
    sa.Column('ptoc_upload_id', sa.Integer(), nullable=True),
    sa.Column('tracker_upload_ids', JSON, nullable=False),
    sa.Column('stage1_run_id', sa.Integer(), nullable=True),
    sa.Column('stage2_run_id', sa.Integer(), nullable=True),
    sa.Column('stage3_run_id', sa.Integer(), nullable=True),
    sa.Column('tolerance_paise', sa.BigInteger(), nullable=False),
    sa.Column('start_serial', sa.Integer(), nullable=True),
    sa.Column('last_error', JSON, nullable=True),
    sa.Column('state', sa.String(length=16), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('submitted_by', sa.Integer(), nullable=True),
    sa.Column('submitted_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('approved_by', sa.Integer(), nullable=True),
    sa.Column('approved_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['obr_upload_id'], ['uploads.id'], ),
    sa.ForeignKeyConstraint(['emsis_upload_id'], ['uploads.id'], ),
    sa.ForeignKeyConstraint(['sap_upload_id'], ['uploads.id'], ),
    sa.ForeignKeyConstraint(['ptoc_upload_id'], ['uploads.id'], ),
    sa.ForeignKeyConstraint(['stage1_run_id'], ['runs.id'], ),
    sa.ForeignKeyConstraint(['stage2_run_id'], ['stage2_runs.id'], ),
    sa.ForeignKeyConstraint(['stage3_run_id'], ['stage3_runs.id'], ),
    sa.ForeignKeyConstraint(['created_by'], ['users.id'], ),
    sa.ForeignKeyConstraint(['submitted_by'], ['users.id'], ),
    sa.ForeignKeyConstraint(['approved_by'], ['users.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('month')
    )
    # Months reconciled before the month page: one close on the chain of the month's latest stage 3 run
    # (approved first). It is approved only when all three runs are.
    op.execute("""
        INSERT INTO revenue_closes (month, obr_upload_id, emsis_upload_id, sap_upload_id, ptoc_upload_id,
            tracker_upload_ids, stage1_run_id, stage2_run_id, stage3_run_id, tolerance_paise, start_serial, state,
            created_by, created_at, approved_by, approved_at)
        SELECT DISTINCT ON (s3.month) s3.month, r.obr_upload_id, r.emsis_upload_id, s2.sap_upload_id, s2.ptoc_upload_id,
            s3.tracker_upload_ids, r.id, s2.id, s3.id, s3.tolerance_paise, s3.start_serial,
            CASE WHEN r.state = 'approved' AND s2.state = 'approved' AND s3.state = 'approved' THEN 'approved' ELSE 'draft' END,
            s3.created_by, s3.created_at,
            CASE WHEN r.state = 'approved' AND s2.state = 'approved' AND s3.state = 'approved' THEN s3.approved_by END,
            CASE WHEN r.state = 'approved' AND s2.state = 'approved' AND s3.state = 'approved' THEN s3.approved_at END
        FROM stage3_runs s3
        JOIN stage2_runs s2 ON s2.id = s3.stage2_run_id
        JOIN runs r ON r.id = s2.stage1_run_id
        ORDER BY s3.month, (s3.state = 'approved') DESC, s3.id DESC
    """)


def downgrade() -> None:
    op.drop_table('revenue_closes')
