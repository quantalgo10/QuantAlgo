"""Add ml_prediction_id column for outcome tracking

Revision ID: 003_ml_prediction_tracking
Revises: 002_trade_schema_sync
Create Date: 2025-12-31

This migration adds ML prediction tracking:
1. Adds ml_prediction_id column to trade table
2. Creates outcome_tracking table for prediction results
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB


# revision identifiers, used by Alembic.
revision: str = '003_ml_prediction_tracking'
down_revision: Union[str, None] = '002_trade_schema_sync'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add ML prediction tracking columns and table."""
    
    # Add ml_prediction_id to trade table
    op.add_column('trade', sa.Column('ml_prediction_id', sa.String(50), nullable=True))
    
    # Create index for faster lookups
    op.create_index('ix_trade_ml_prediction_id', 'trade', ['ml_prediction_id'])
    
    # Create outcome_tracking table for ML prediction outcomes
    op.create_table(
        'ml_prediction_outcome',
        sa.Column('id', sa.Integer, primary_key=True, autoincrement=True),
        sa.Column('prediction_id', sa.String(50), nullable=False, unique=True, index=True),
        sa.Column('option_type', sa.String(10), nullable=False),  # CE or PE
        sa.Column('predicted_at', sa.DateTime, nullable=False),
        sa.Column('win_probability', sa.Float, nullable=False),
        sa.Column('recommendation', sa.String(20), nullable=False),
        sa.Column('agreement', sa.String(20), nullable=True),
        sa.Column('trade_id', sa.Integer, sa.ForeignKey('trade.id'), nullable=True),
        sa.Column('trade_pnl', sa.Float, nullable=True),
        sa.Column('actual_outcome', sa.String(10), nullable=True),  # WIN, LOSS, or NULL
        sa.Column('outcome_recorded_at', sa.DateTime, nullable=True),
        sa.Column('model_metadata', JSONB, nullable=True),  # Model versions, confidences
    )
    
    # Drop and recreate the trades view to include ml_prediction_id
    op.execute("DROP VIEW IF EXISTS trades;")
    
    op.execute("""
        CREATE VIEW trades AS
        SELECT 
            id,
            NULL::integer AS user_id,
            timestamp AS entry_time,
            NULL::timestamp AS exit_time,
            symbol,
            action AS side,
            COALESCE(entry_price, price) AS entry_price,
            exit_price,
            quantity AS qty,
            pnl,
            strategy_id AS strategy,
            signal_snapshot,
            exit_reason,
            contract_type,
            ml_prediction_id
        FROM trade;
    """)
    
    print("✅ Migration 003: Added ml_prediction_id and outcome_tracking table")


def downgrade() -> None:
    """Remove ML prediction tracking."""
    
    # Restore original trades view
    op.execute("""
        CREATE OR REPLACE VIEW trades AS
        SELECT 
            id,
            NULL::integer AS user_id,
            timestamp AS entry_time,
            NULL::timestamp AS exit_time,
            symbol,
            action AS side,
            COALESCE(entry_price, price) AS entry_price,
            exit_price,
            quantity AS qty,
            pnl,
            strategy_id AS strategy,
            signal_snapshot,
            exit_reason,
            contract_type
        FROM trade;
    """)
    
    # Drop outcome tracking table
    op.drop_table('ml_prediction_outcome')
    
    # Remove index and column
    op.drop_index('ix_trade_ml_prediction_id', table_name='trade')
    op.drop_column('trade', 'ml_prediction_id')
