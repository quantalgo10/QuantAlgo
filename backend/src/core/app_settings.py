"""
Application Settings - Store runtime configuration in PostgreSQL
"""
import logging
from typing import Optional, Dict, Any
from sqlalchemy import create_engine, Column, String, Boolean, DateTime
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, Session
from datetime import datetime
import os

logger = logging.getLogger(__name__)

Base = declarative_base()


class AppSetting(Base):
    """Store application settings in database"""
    __tablename__ = 'app_settings'
    
    key = Column(String, primary_key=True)
    value = Column(String, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class SettingsManager:
    """
    Manage application settings in PostgreSQL
    Thread-safe singleton for runtime settings
    """
    _instance = None
    _session_factory = None
    
    def __new__(cls):
        if cls._instance is None:
            cls._instance = super(SettingsManager, cls).__new__(cls)
            cls._instance._initialized = False
        return cls._instance
    
    def __init__(self):
        if self._initialized:
            return
            
        # Get database URL from environment
        db_url = os.getenv('DATABASE_URL', 'postgresql+psycopg2://postgres:postgres@localhost:5432/quantalgo_db')
        
        try:
            # Create engine and session factory
            engine = create_engine(db_url, pool_pre_ping=True)
            Base.metadata.create_all(engine)
            self._session_factory = sessionmaker(bind=engine)
            self._initialized = True
            logger.info("SettingsManager initialized with PostgreSQL")
        except Exception as e:
            logger.error(f"Failed to initialize SettingsManager: {e}")
            self._initialized = False
    
    def _get_session(self) -> Optional[Session]:
        """Get database session"""
        if not self._session_factory:
            return None
        return self._session_factory()
    
    def get(self, key: str, default: Any = None) -> Any:
        """Get setting value by key"""
        session = self._get_session()
        if not session:
            return default
            
        try:
            setting = session.query(AppSetting).filter(AppSetting.key == key).first()
            return setting.value if setting else default
        except Exception as e:
            logger.error(f"Failed to get setting {key}: {e}")
            return default
        finally:
            session.close()
    
    def set(self, key: str, value: Any) -> bool:
        """Set setting value"""
        session = self._get_session()
        if not session:
            return False
            
        try:
            setting = session.query(AppSetting).filter(AppSetting.key == key).first()
            value_str = str(value).lower() if isinstance(value, bool) else str(value)
            
            if setting:
                setting.value = value_str
                setting.updated_at = datetime.utcnow()
            else:
                setting = AppSetting(key=key, value=value_str)
                session.add(setting)
            
            session.commit()
            logger.info(f"Setting {key} updated to {value_str}")
            return True
        except Exception as e:
            session.rollback()
            logger.error(f"Failed to set setting {key}: {e}")
            return False
        finally:
            session.close()
    
    def get_bool(self, key: str, default: bool = False) -> bool:
        """Get boolean setting"""
        value = self.get(key)
        if value is None:
            return default
        return str(value).lower() in ('true', '1', 'yes', 'on')
    
    def get_all(self) -> Dict[str, str]:
        """Get all settings"""
        session = self._get_session()
        if not session:
            return {}
            
        try:
            settings = session.query(AppSetting).all()
            return {s.key: s.value for s in settings}
        except Exception as e:
            logger.error(f"Failed to get all settings: {e}")
            return {}
        finally:
            session.close()
    
    def delete(self, key: str) -> bool:
        """Delete setting"""
        session = self._get_session()
        if not session:
            return False
            
        try:
            setting = session.query(AppSetting).filter(AppSetting.key == key).first()
            if setting:
                session.delete(setting)
                session.commit()
                return True
            return False
        except Exception as e:
            session.rollback()
            logger.error(f"Failed to delete setting {key}: {e}")
            return False
        finally:
            session.close()


# Singleton instance
settings_manager = SettingsManager()
