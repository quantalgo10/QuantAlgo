"""
Strategy Configuration Routes
API endpoints for strategy parameters management.
"""
import json
import logging
import os
from pathlib import Path
from fastapi import APIRouter, Request, Depends, HTTPException
from fastapi.responses import JSONResponse

router = APIRouter(prefix="/api", tags=["Strategy"])
logger = logging.getLogger(__name__)


# 🔒 SECURITY: API key verification for sensitive endpoints
async def verify_api_key(request: Request):
    """Verify API key for protected strategy endpoints."""
    provided_key = request.headers.get('X-API-Key')
    expected_key = os.getenv('API_KEY', '').strip()
    
    # Skip auth in development if explicitly allowed
    is_production = os.getenv('ENVIRONMENT', 'development').lower() == 'production'
    allow_insecure = os.getenv('ALLOW_INSECURE_LOCAL', '0').lower() in {'1', 'true'}
    
    if not is_production and allow_insecure:
        logger.warning("[STRATEGY] ⚠️ Auth bypassed in development mode")
        return True
    
    if not expected_key or expected_key == 'change_me_before_production':
        logger.warning("[STRATEGY] ⚠️ API_KEY not configured - blocking request")
        raise HTTPException(status_code=401, detail="API key not configured")
    
    if provided_key != expected_key:
        logger.warning(f"[STRATEGY] ❌ Invalid API key from {request.client.host}")
        raise HTTPException(status_code=401, detail="Invalid API key")
    
    return True


def get_app():
    """Get FastAPI app instance from request state"""
    from mcx import app
    return app


def get_strategy_instance():
    """Get a strategy instance for parameter access"""
    from src.strategies.strategy import HighWinRateStrategy
    return HighWinRateStrategy(contract_hub=None)


@router.get('/strategy_params')
async def get_strategy_params(request: Request):
    """Get strategy parameters — Postgres config_manager SSOT; JSON is seed/export only."""
    try:
        from src.core.strategy_config_manager import config_manager
        params = config_manager.get_full_config(use_cache=True) or {}
        if params:
            return params
        config_file = Path('src/config/strategy_params.json')
        if config_file.exists():
            return json.loads(config_file.read_text())
        return get_strategy_instance().get_params()
    except Exception as e:
        logger.error(f"Failed to load strategy params: {e}")
        return JSONResponse(content={"error": "Failed to load strategy parameters"}, status_code=500)


@router.post('/strategy_params')
async def update_strategy_params(request: Request, _auth: bool = Depends(verify_api_key)):
    """Update strategy parameters in Postgres; export JSON as backup only."""
    try:
        from src.core.strategy_config_manager import config_manager
        new_params = await request.json()
        updated = []
        for category, values in (new_params or {}).items():
            if isinstance(values, dict) and category in getattr(config_manager, 'CATEGORIES', ()):
                if config_manager.update_category(category, values, updated_by='api/strategy_params'):
                    updated.append(category)
            elif isinstance(values, dict):
                # Unknown top-level keys: try field-wise into matching categories if present
                for field, value in values.items():
                    if config_manager.update_field(category, field, value, updated_by='api/strategy_params'):
                        updated.append(f"{category}.{field}")

        # Export snapshot for seed/backup (not runtime SSOT)
        try:
            config_file = Path('src/config/strategy_params.json')
            snapshot = config_manager.get_full_config(use_cache=False) or {}
            config_file.write_text(json.dumps(snapshot, indent=2))
        except Exception as export_err:
            logger.warning(f"Strategy JSON export failed (DB write OK): {export_err}")

        logger.info(f"Strategy params updated in DB: {updated}")
        return {"success": True, "updated": updated, "source": "postgres"}
    except Exception as e:
        logger.error(f"Failed to update strategy params: {e}")
        return JSONResponse(content={"error": str(e)}, status_code=500)


@router.get('/strategy_params_schema')
async def api_strategy_params_schema(request: Request):
    """Return JSON schema + current values for strategy parameters from config system."""
    try:
        app = get_app()
        
        # Get fresh parameters from strategy config system
        if hasattr(app, 'ws') and app.ws:
            current_params = app.ws.strategy_ce.get_params()
        else:
            temp_strategy = get_strategy_instance()
            current_params = temp_strategy.get_params()
            
        schema = []
        for key, val in current_params.items():
            schema.append({
                'name': key,
                'type': type(val).__name__,
                'default': val,
                'current': val
            })
        return {'params': schema}
    except Exception as e:
        logger.error(f"Failed to get strategy params schema: {e}")
        return JSONResponse(content={'error': 'Failed to load strategy parameters schema'}, status_code=500)


@router.post('/reload_strategy_params')
async def api_reload_strategy_params():
    """Force reload strategy parameters from JSON file using proper config system"""
    try:
        from mcx import reload_strategy_params
        app = get_app()
        
        success = reload_strategy_params()
        if success:
            # Get the reloaded parameters from config system
            if hasattr(app, 'ws') and app.ws:
                current_params = app.ws.strategy_ce.get_params()
            else:
                temp_strategy = get_strategy_instance()
                current_params = temp_strategy.get_params()
            return {'success': True, 'params': current_params}
        else:
            return {'success': False, 'error': 'Failed to reload parameters'}
    except Exception as e:
        return JSONResponse(content={'success': False, 'error': str(e)}, status_code=500)
