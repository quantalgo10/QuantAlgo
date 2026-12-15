#!/usr/bin/env python3
"""
Launcher for Option Chain Viewer

This script runs the option chain viewer from its location in src/tools/
"""

import sys
from pathlib import Path

# Add src directory to Python path
src_path = Path(__file__).parent / "src"
sys.path.insert(0, str(src_path))

# Import and run the option chain viewer
from tools.crudeoil_option_live_mcx import live_loop
import asyncio

if __name__ == "__main__":
    print("🛢️  Starting CRUDEOIL Option Chain Viewer...")
    asyncio.run(live_loop())
