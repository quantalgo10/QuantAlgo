"""
Strategy Config API - CRUD + History + Rollback

Endpoints:
- GET  /api/config                    - Get full config
- GET  /api/config/{category}         - Get category config
- PUT  /api/config/{category}         - Update category
- PUT  /api/config/{category}/{field} - Update single field
- GET  /api/config/history            - Get change history
- POST /api/config/rollback           - Rollback to previous version
- POST /api/config/seed               - Seed from JSON (admin only)
- GET  /api/config/stats              - Get config stats
"""
import logging
from typing import Any, Optional
from fastapi import APIRouter, HTTPException, Request, Query
from pydantic import BaseModel

from src.core.strategy_config_manager import config_manager

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/config", tags=["Strategy Config"])


def _apply_config_to_live_strategies() -> dict:
    """Reload config into running CE/PE strategy instances (not just the DB cache)."""
    reloaded = []
    try:
        from mcx import app
        ws = getattr(app, 'ws', None)
        if not ws:
            return {'reloaded': reloaded, 'ws_available': False}
        for name in ('strategy_ce', 'strategy_pe'):
            strat = getattr(ws, name, None)
            if strat is not None and hasattr(strat, 'reload_config'):
                try:
                    if strat.reload_config():
                        reloaded.append(name)
                        logger.info(f"✅ Reloaded live strategy config: {name}")
                    else:
                        logger.warning(f"⚠️ reload_config returned False for {name}")
                except Exception as e:
                    logger.error(f"❌ Failed to reload {name}: {e}")
        return {'reloaded': reloaded, 'ws_available': True}
    except Exception as e:
        logger.error(f"❌ _apply_config_to_live_strategies failed: {e}")
        return {'reloaded': reloaded, 'error': str(e)}


# ═══════════════════════════════════════════════════════════════════════
# REQUEST MODELS
# ═══════════════════════════════════════════════════════════════════════

class UpdateFieldRequest(BaseModel):
    value: Any
    
class UpdateCategoryRequest(BaseModel):
    config: dict
    
class RollbackRequest(BaseModel):
    category: str
    version: Optional[int] = None
    history_id: Optional[int] = None


# ═══════════════════════════════════════════════════════════════════════
# READ ENDPOINTS
# ═══════════════════════════════════════════════════════════════════════

@router.get("")
@router.get("/")
async def get_full_config(use_cache: bool = True):
    """
    Get full strategy configuration.
    Returns all categories as a single dict (same structure as old JSON).
    """
    try:
        config = config_manager.get_full_config(use_cache=use_cache)
        return {
            "success": True,
            "config": config,
            "categories": list(config.keys())
        }
    except Exception as e:
        logger.error(f"Failed to get config: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/categories")
async def list_categories():
    """List all available config categories."""
    return {
        "success": True,
        "categories": config_manager.CATEGORIES
    }


@router.get("/category/{category}")
async def get_category_config(category: str):
    """Get configuration for a specific category."""
    try:
        config = config_manager.get_category(category)
        if not config:
            raise HTTPException(status_code=404, detail=f"Category not found: {category}")
        
        return {
            "success": True,
            "category": category,
            "config": config
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get category {category}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/category/{category}/{field}")
async def get_field_value(category: str, field: str):
    """Get a specific field value."""
    try:
        value = config_manager.get_field(category, field)
        if value is None:
            raise HTTPException(status_code=404, detail=f"Field not found: {category}.{field}")
        
        return {
            "success": True,
            "category": category,
            "field": field,
            "value": value
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get field {category}.{field}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/instrument/{instrument_key}")
async def get_instrument_override(instrument_key: str):
    """
    Get instrument-specific overrides.
    Example: /api/config/instrument/NFO_NIFTY
    """
    try:
        override = config_manager.get_instrument_override(instrument_key)
        return {
            "success": True,
            "instrument": instrument_key,
            "override": override,
            "has_override": bool(override)
        }
    except Exception as e:
        logger.error(f"Failed to get instrument override {instrument_key}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ═══════════════════════════════════════════════════════════════════════
# WRITE ENDPOINTS
# ═══════════════════════════════════════════════════════════════════════

@router.put("/category/{category}/{field}")
async def update_field(category: str, field: str, payload: UpdateFieldRequest, request: Request):
    """
    Update a single field within a category.
    Records history and sends Telegram notification.
    """
    try:
        # Get user info
        updated_by = request.client.host if request.client else 'api'
        
        # Validate category exists
        current = config_manager.get_category(category)
        if not current:
            raise HTTPException(status_code=404, detail=f"Category not found: {category}")
        
        # Get old value for response
        old_value = current.get(field)
        
        # Update
        success = config_manager.update_field(category, field, payload.value, updated_by=updated_by)
        
        if not success:
            raise HTTPException(status_code=500, detail="Failed to update field")

        applied = _apply_config_to_live_strategies()
        
        return {
            "success": True,
            "category": category,
            "field": field,
            "old_value": old_value,
            "new_value": payload.value,
            "updated_by": updated_by,
            "strategies_reloaded": applied.get('reloaded', []),
            "restart_required": not bool(applied.get('reloaded')),
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to update {category}.{field}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.put("/category/{category}")
async def update_category(category: str, payload: UpdateCategoryRequest, request: Request):
    """
    Update entire category configuration.
    Records history with all changed fields.
    """
    try:
        updated_by = request.client.host if request.client else 'api'
        
        success = config_manager.update_category(category, payload.config, updated_by=updated_by)
        
        if not success:
            raise HTTPException(status_code=500, detail="Failed to update category")

        applied = _apply_config_to_live_strategies()
        
        return {
            "success": True,
            "category": category,
            "updated_by": updated_by,
            "strategies_reloaded": applied.get('reloaded', []),
            "restart_required": not bool(applied.get('reloaded')),
        }
        
    except Exception as e:
        logger.error(f"Failed to update category {category}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ═══════════════════════════════════════════════════════════════════════
# HISTORY & ROLLBACK
# ═══════════════════════════════════════════════════════════════════════

@router.get("/history")
async def get_history(
    category: Optional[str] = Query(None, description="Filter by category"),
    limit: int = Query(50, ge=1, le=500)
):
    """
    Get configuration change history.
    Optionally filter by category.
    """
    try:
        history = config_manager.get_history(category=category, limit=limit)
        
        # Format timestamps for JSON
        for record in history:
            if record.get('changed_at'):
                record['changed_at'] = record['changed_at'].isoformat()
        
        return {
            "success": True,
            "history": history,
            "count": len(history),
            "category_filter": category
        }
        
    except Exception as e:
        logger.error(f"Failed to get history: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/rollback")
async def rollback_config(payload: RollbackRequest, request: Request):
    """
    Rollback a category to a previous version.
    Specify either version number or history_id.
    """
    try:
        rolled_back_by = request.client.host if request.client else 'api'
        
        success = config_manager.rollback(
            category=payload.category,
            version=payload.version,
            history_id=payload.history_id,
            rolled_back_by=rolled_back_by
        )
        
        if not success:
            raise HTTPException(status_code=500, detail="Rollback failed")

        applied = _apply_config_to_live_strategies()
        
        return {
            "success": True,
            "category": payload.category,
            "rolled_back_to_version": payload.version,
            "rolled_back_by": rolled_back_by,
            "strategies_reloaded": applied.get('reloaded', []),
            "restart_required": not bool(applied.get('reloaded')),
        }
        
    except Exception as e:
        logger.error(f"Rollback failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ═══════════════════════════════════════════════════════════════════════
# ADMIN OPERATIONS
# ═══════════════════════════════════════════════════════════════════════

@router.post("/seed")
async def seed_from_json(force: bool = False):
    """
    Seed PostgreSQL from JSON file.
    Only runs if tables are empty (unless force=True).
    """
    try:
        success = config_manager.seed_from_json(force=force)
        
        if not success:
            raise HTTPException(status_code=500, detail="Seeding failed")
        
        return {
            "success": True,
            "message": "Config seeded from JSON",
            "forced": force
        }
        
    except Exception as e:
        logger.error(f"Seed failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/export")
async def export_to_json(path: Optional[str] = None):
    """Export current PostgreSQL config to JSON file (backup)."""
    try:
        success = config_manager.export_to_json(path=path)
        
        if not success:
            raise HTTPException(status_code=500, detail="Export failed")
        
        return {
            "success": True,
            "message": "Config exported to JSON"
        }
        
    except Exception as e:
        logger.error(f"Export failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/stats")
async def get_config_stats():
    """Get configuration manager statistics."""
    try:
        stats = config_manager.get_stats()
        return {
            "success": True,
            "stats": stats
        }
    except Exception as e:
        logger.error(f"Failed to get stats: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/reload")
async def reload_config():
    """Force reload config from PostgreSQL into cache AND live CE/PE strategies."""
    try:
        config_manager._invalidate_cache()
        config = config_manager.get_full_config(use_cache=False)
        applied = _apply_config_to_live_strategies()
        
        return {
            "success": True,
            "message": "Config reloaded from PostgreSQL",
            "categories": list(config.keys()),
            "strategies_reloaded": applied.get('reloaded', []),
        }
        
    except Exception as e:
        logger.error(f"Reload failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))
