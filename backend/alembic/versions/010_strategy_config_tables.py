"""
Strategy Config Tables - PostgreSQL as Single Source of Truth

Creates:
- strategy_config: Category-level JSONB config storage
- strategy_config_history: Version history for rollback

Revision ID: 010_strategy_config
Revises: 009
Create Date: 2026-01-13
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = '010_strategy_config'
down_revision = '004_app_config'
branch_labels = None
depends_on = None


def upgrade():
    # Main config table - category level JSONB
    op.create_table(
        'strategy_config',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('category', sa.String(50), unique=True, nullable=False),
        sa.Column('config', JSONB, nullable=False, default={}),
        sa.Column('description', sa.Text()),
        sa.Column('is_locked', sa.Boolean(), default=False),  # Prevent accidental changes
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.func.now(), onupdate=sa.func.now()),
        sa.Column('updated_by', sa.String(100)),
        sa.Column('version', sa.Integer(), default=1),
    )
    
    # History table for rollback
    op.create_table(
        'strategy_config_history',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('category', sa.String(50), nullable=False),
        sa.Column('old_config', JSONB),
        sa.Column('new_config', JSONB),
        sa.Column('changed_fields', sa.ARRAY(sa.String)),  # ['base_threshold', 'min_threshold']
        sa.Column('change_summary', sa.Text()),  # Human readable: "base_threshold: 0.50 → 0.55"
        sa.Column('changed_by', sa.String(100)),
        sa.Column('changed_at', sa.DateTime(), server_default=sa.func.now()),
        sa.Column('version', sa.Integer()),
        sa.Column('rollback_of', sa.Integer()),  # If this was a rollback, which history ID
    )
    
    # Index for fast lookups
    op.create_index('idx_strategy_config_category', 'strategy_config', ['category'])
    op.create_index('idx_strategy_config_history_category', 'strategy_config_history', ['category'])
    op.create_index('idx_strategy_config_history_changed_at', 'strategy_config_history', ['changed_at'])


def downgrade():
    op.drop_index('idx_strategy_config_history_changed_at')
    op.drop_index('idx_strategy_config_history_category')
    op.drop_index('idx_strategy_config_category')
    op.drop_table('strategy_config_history')
    op.drop_table('strategy_config')
