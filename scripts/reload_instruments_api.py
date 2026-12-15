import sys
import os
import logging

# Add backend to path
sys.path.append(os.path.join(os.path.dirname(__file__), '..', 'backend'))

from src.data.instrument_loader import load_instruments_from_api_to_db

# Setup logging
logging.basicConfig(level=logging.INFO)

if __name__ == "__main__":
    print("Starting Instrument Reload from API...")
    try:
        success = load_instruments_from_api_to_db()
        if success:
            print("Instruments reloaded successfully from API!")
        else:
            print("Failed to reload instruments.")
            sys.exit(1)
    except Exception as e:
        print(f"Error during reload: {e}")
        sys.exit(1)
