"""Initial schema - users and trades tables

Revision ID: 001_initial
Revises: 
Create Date: 2025-12-30 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '001_initial'
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """
    Create initial database schema.
    
    Tables:
    - users: User accounts and authentication
    - trades: Trade execution history
    - signals: Trading signal log
    - strategy_params: Strategy configuration snapshots
    """
    
    # =========================================================================
    # USERS TABLE
    # =========================================================================
    op.create_table(
        'users',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('email', sa.String(255), unique=True, nullable=False),
        sa.Column('password_hash', sa.String(255), nullable=True),
        sa.Column('name', sa.String(100), nullable=True),
        sa.Column('role', sa.String(20), server_default='user', nullable=False),
        sa.Column('is_active', sa.Boolean(), server_default='true', nullable=False),
        sa.Column('broker_connected', sa.Boolean(), server_default='false', nullable=False),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.func.now(), onupdate=sa.func.now()),
        sa.Column('last_login', sa.DateTime(), nullable=True),
    )
    
    op.create_index('idx_users_email', 'users', ['email'])
    op.create_index('idx_users_role', 'users', ['role'])
    
    # =========================================================================
    # TRADES TABLE
    # =========================================================================
    op.create_table(
        'trades',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id'), nullable=True),
        sa.Column('order_id', sa.String(50), unique=True, nullable=True),
        sa.Column('symbol', sa.String(50), nullable=False),
        sa.Column('symbol_token', sa.String(20), nullable=True),
        sa.Column('exchange', sa.String(10), server_default='MCX', nullable=False),
        sa.Column('side', sa.String(10), nullable=False),  # BUY/SELL
        sa.Column('qty', sa.Integer(), nullable=False),
        sa.Column('price', sa.Numeric(12, 2), nullable=False),
        sa.Column('order_type', sa.String(20), server_default='MARKET'),
        sa.Column('status', sa.String(20), server_default='PENDING'),
        sa.Column('mode', sa.String(20), server_default='paper'),  # paper/live
        sa.Column('pnl', sa.Numeric(12, 2), nullable=True),
        sa.Column('signal_id', sa.Integer(), nullable=True),
        sa.Column('entry_time', sa.DateTime(), server_default=sa.func.now()),
        sa.Column('exit_time', sa.DateTime(), nullable=True),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now()),
    )
    
    op.create_index('idx_trades_symbol', 'trades', ['symbol'])
    op.create_index('idx_trades_user', 'trades', ['user_id'])
    op.create_index('idx_trades_status', 'trades', ['status'])
    op.create_index('idx_trades_mode', 'trades', ['mode'])
    op.create_index('idx_trades_entry_time', 'trades', ['entry_time'])
    
    # =========================================================================
    # SIGNALS TABLE
    # =========================================================================
    op.create_table(
        'signals',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('symbol', sa.String(50), nullable=False),
        sa.Column('exchange', sa.String(10), server_default='MCX'),
        sa.Column('signal_type', sa.String(20), nullable=False),  # BUY/SELL/HOLD
        sa.Column('strength', sa.Numeric(5, 2), nullable=True),  # 0-100
        sa.Column('price_at_signal', sa.Numeric(12, 2), nullable=False),
        sa.Column('indicators', sa.JSON(), nullable=True),  # RSI, MACD, etc.
        sa.Column('executed', sa.Boolean(), server_default='false'),
        sa.Column('execution_price', sa.Numeric(12, 2), nullable=True),
        sa.Column('outcome', sa.String(20), nullable=True),  # WIN/LOSS/PENDING
        sa.Column('pnl', sa.Numeric(12, 2), nullable=True),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now()),
    )
    
    op.create_index('idx_signals_symbol', 'signals', ['symbol'])
    op.create_index('idx_signals_type', 'signals', ['signal_type'])
    op.create_index('idx_signals_created', 'signals', ['created_at'])
    
    # =========================================================================
    # STRATEGY PARAMS SNAPSHOTS TABLE
    # =========================================================================
    op.create_table(
        'strategy_params_history',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('params', sa.JSON(), nullable=False),
        sa.Column('changed_by', sa.String(100), nullable=True),
        sa.Column('reason', sa.String(255), nullable=True),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now()),
    )
    
    # =========================================================================
    # DAILY STATS TABLE
    # =========================================================================
    op.create_table(
        'daily_stats',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('date', sa.Date(), unique=True, nullable=False),
        sa.Column('total_trades', sa.Integer(), server_default='0'),
        sa.Column('winning_trades', sa.Integer(), server_default='0'),
        sa.Column('losing_trades', sa.Integer(), server_default='0'),
        sa.Column('gross_pnl', sa.Numeric(14, 2), server_default='0'),
        sa.Column('net_pnl', sa.Numeric(14, 2), server_default='0'),
        sa.Column('max_drawdown', sa.Numeric(14, 2), server_default='0'),
        sa.Column('mode', sa.String(20), server_default='paper'),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now()),
    )
    
    op.create_index('idx_daily_stats_date', 'daily_stats', ['date'])


def downgrade() -> None:
    """Remove all tables in reverse order."""
    op.drop_table('daily_stats')
    op.drop_table('strategy_params_history')
    op.drop_table('signals')
    op.drop_table('trades')
    op.drop_table('users')
