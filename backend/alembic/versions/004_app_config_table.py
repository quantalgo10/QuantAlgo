"""Add app_config table for persistent settings

Revision ID: 004_app_config
Revises: 003_ml_prediction_tracking
Create Date: 2026-01-03 00:15:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB


# revision identifiers, used by Alembic.
revision: str = '004_app_config'
down_revision: Union[str, None] = '003_ml_prediction_tracking'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create app_config table for persistent configuration storage."""
    
    op.create_table(
        'app_config',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('key', sa.String(100), unique=True, nullable=False),
        sa.Column('value', JSONB, nullable=False),
        sa.Column('description', sa.String(255), nullable=True),
        sa.Column('updated_by', sa.String(100), nullable=True),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.func.now(), onupdate=sa.func.now()),
    )
    
    op.create_index('idx_app_config_key', 'app_config', ['key'])
    
    # Insert default strategy settings
    op.execute("""
        INSERT INTO app_config (key, value, description) VALUES
        ('strategy_settings', 
         '{"signal_threshold": 0.40, "min_persistence": 8, "warmup_time": 30, "ema5_period": 5, "ema21_period": 21, "confirmation_required": true, "trend_alignment": true, "use_greeks": true}'::jsonb,
         'Strategy configuration: thresholds, filters, EMA settings')
    """)


def downgrade() -> None:
    """Remove app_config table."""
    op.drop_table('app_config')
