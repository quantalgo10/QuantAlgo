"""
Custom JSON Encoder for NumPy and Pandas Types
Handles serialization of scientific computing types for API responses
"""
import json
import numpy as np
import pandas as pd
from datetime import date, datetime, time


class CustomJSONEncoder(json.JSONEncoder):
    """Custom JSON encoder for NumPy and Pandas types"""

    def default(self, obj):
        """Convert NumPy/Pandas objects to JSON-serializable types"""
        if isinstance(obj, np.integer):
            return int(obj)

        if isinstance(obj, np.floating):
            if np.isnan(obj):
                return None
            return float(obj)

        if isinstance(obj, np.ndarray):
            return obj.tolist()

        if isinstance(obj, pd.Timestamp):
            return obj.isoformat()
        
        if isinstance(obj, (date, datetime)):
            return obj.isoformat()
        
        if isinstance(obj, time):
            return obj.isoformat()

        if isinstance(obj, pd.DataFrame):
            return obj.replace({np.nan: None}).to_dict(orient='records')

        if isinstance(obj, float):
            if np.isnan(obj):
                return None
            return float(obj)

        return super().default(obj)


def custom_json_dumps(obj, **kwargs):
    """json.dumps wrapper that always applies CustomJSONEncoder."""
    kwargs.setdefault('cls', CustomJSONEncoder)
    return json.dumps(obj, **kwargs)


def custom_json_loads(s, **kwargs):
    """json.loads passthrough for symmetry with dumps."""
    return json.loads(s, **kwargs)


class _SocketIOJSONAdapter:
    """Adapter that exposes dumps/loads attributes expected by python-socketio."""

    dumps = staticmethod(custom_json_dumps)
    loads = staticmethod(custom_json_loads)


# Export a module-like adapter instance for socketio.AsyncServer(json=...)
socketio_json = _SocketIOJSONAdapter()
