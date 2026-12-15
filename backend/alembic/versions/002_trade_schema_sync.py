"""Add trade table compatibility view and sync schema

Revision ID: 002_trade_schema_sync
Revises: 001_initial
Create Date: 2025-12-31 00:00:00.000000

This migration:
1. Creates a 'trades' view that maps the 'trade' table columns to the expected names
2. This provides backward compatibility for code expecting the 'trades' table
3. The actual data stays in the 'trade' table (used by paper_trader and database_manager)

Schema mapping:
- trade.action -> trades.side
- trade.timestamp -> trades.entry_time  
- trade.quantity -> trades.qty
- trade.strategy_id -> trades.strategy
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '002_trade_schema_sync'
down_revision: Union[str, None] = '001_initial'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """
    Create a 'trades' view for backward compatibility with code 
    that expects the 'trades' table with different column names.
    
    This allows both old and new code to work seamlessly.
    """
    
    # First, drop the old 'trades' table if it exists (from 001_initial)
    # We'll replace it with a view
    op.execute("""
        DROP TABLE IF EXISTS trades CASCADE;
    """)
    
    # Create a view that maps 'trade' columns to expected 'trades' column names
    op.execute("""
        CREATE OR REPLACE VIEW trades AS
        SELECT 
            id,
            NULL::integer AS user_id,
            order_id,
            symbol,
            NULL::varchar(20) AS symbol_token,
            'MCX'::varchar(10) AS exchange,
            action AS side,
            quantity AS qty,
            price,
            'MARKET'::varchar(20) AS order_type,
            'CLOSED'::varchar(20) AS status,
            'paper'::varchar(20) AS mode,
            pnl,
            NULL::integer AS signal_id,
            timestamp AS entry_time,
            NULL::timestamp AS exit_time,
            timestamp AS created_at,
            -- Additional columns from trade table
            strategy_id AS strategy,
            contract_type,
            entry_price,
            exit_price,
            exit_reason
        FROM trade;
    """)
    
    # Add comment explaining the view
    op.execute("""
        COMMENT ON VIEW trades IS 
        'Compatibility view mapping trade table columns to legacy trades schema. '
        'Actual data is stored in the trade table.';
    """)


def downgrade() -> None:
    """Remove the trades view."""
    op.execute("DROP VIEW IF EXISTS trades;")
    
    # Optionally recreate the original trades table from 001_initial
    # But we don't want to lose data, so just drop the view
