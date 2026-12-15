"""
Alembic Environment Configuration
==================================

Configures Alembic to:
1. Load database URL from environment variables
2. Auto-detect model changes for migrations
3. Run migrations online or offline
"""

import os
import sys
from logging.config import fileConfig

from sqlalchemy import engine_from_config
from sqlalchemy import pool
from alembic import context

# Add the backend directory to Python path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Load environment variables
from dotenv import load_dotenv
load_dotenv()

# This is the Alembic Config object
config = context.config

# Interpret the config file for Python logging
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Import your models' MetaData object for 'autogenerate' support
# from src.data.models import Base
# target_metadata = Base.metadata

# For now, use None (manual migrations only)
target_metadata = None


def get_database_url() -> str:
    """
    Build database URL from environment variables.
    Supports both individual vars and DATABASE_URL.
    """
    # Check for complete DATABASE_URL first
    database_url = os.getenv('DATABASE_URL')
    if database_url:
        return database_url
    
    # Build from individual components
    db_host = os.getenv('DB_HOST', os.getenv('POSTGRES_HOST', 'localhost'))
    db_port = os.getenv('DB_PORT', os.getenv('POSTGRES_PORT', '5432'))
    db_user = os.getenv('DB_USER', os.getenv('POSTGRES_USER', 'postgres'))
    db_pass = os.getenv('DB_PASSWORD', os.getenv('POSTGRES_PASSWORD', 'postgres'))
    db_name = os.getenv('DB_NAME', os.getenv('POSTGRES_DB', 'quantalgo'))
    
    return f"postgresql://{db_user}:{db_pass}@{db_host}:{db_port}/{db_name}"


def run_migrations_offline() -> None:
    """
    Run migrations in 'offline' mode.
    
    This configures the context with just a URL and not an Engine,
    though an Engine is acceptable here as well. By skipping the Engine
    creation we don't even need a DBAPI to be available.
    
    Calls to context.execute() here emit the given string to the
    script output.
    """
    url = get_database_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """
    Run migrations in 'online' mode.
    
    In this scenario we need to create an Engine and associate
    a connection with the context.
    """
    # Override the SQLAlchemy URL from alembic.ini
    configuration = config.get_section(config.config_ini_section)
    configuration["sqlalchemy.url"] = get_database_url()
    
    connectable = engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection, 
            target_metadata=target_metadata,
            compare_type=True,  # Detect column type changes
            compare_server_default=True,  # Detect default value changes
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
