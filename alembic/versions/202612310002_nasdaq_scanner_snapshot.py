"""add persistent NASDAQ scanner snapshot

Revision ID: 202612310002
Revises: 202605150001
Create Date: 2026-12-31
"""
from alembic import op
import sqlalchemy as sa

revision = '202612310002'
down_revision = '202605150001'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'nasdaq_scanner_snapshots',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('source', sa.String(length=128), nullable=False),
        sa.Column('fetched_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('expected_count', sa.Integer(), nullable=False),
        sa.Column('collected_count', sa.Integer(), nullable=False),
        sa.Column('content_sha256', sa.String(length=64), nullable=False),
        sa.Column('payload', sa.LargeBinary(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint('id = 1', name='ck_nasdaq_scanner_snapshots_singleton'),
        sa.PrimaryKeyConstraint('id'),
    )


def downgrade() -> None:
    op.drop_table('nasdaq_scanner_snapshots')
