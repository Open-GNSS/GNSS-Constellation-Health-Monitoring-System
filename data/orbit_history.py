"""Orbit history loading and save helpers for the private history folder."""

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

# The folder holding orbit history JSON files. When it is not set or missing, loaders stay empty.
_history_dir = os.environ.get("ORBIT_HISTORY_DIR")
HISTORY_DIR = Path(_history_dir).expanduser() if _history_dir else None


def history_key(constellation: str) -> str:
    """The history filename key for a system:
    'BeiDou-3' -> 'beidou3', 'BeiDou-3 MEO' -> 'beidou3_meo', 'GLONASS' -> 'glonass'."""
    return constellation.lower().replace("-", "").replace(" ", "_")


def get_data_file_path(constellation: str, data_type: str) -> Path | None:
    """
    Get the path to one orbit history file.
    
    Args:
        constellation: 'navic', 'qzss', or 'beidou3'
        data_type: file suffix (for example, 'gp_history')
    
    Returns:
        Path to the JSON data file
    """
    if HISTORY_DIR is None:
        return None
    filename = f"{history_key(constellation)}_{data_type}.json"
    return HISTORY_DIR / filename


def load_orbit_history(constellation: str) -> dict:
    """
    Load orbit history rows from JSON.
    
    Args:
        constellation: 'navic', 'qzss', or 'beidou3'
    
    Returns:
        dict with keys: 'satellites' (dict of sat_name -> list of GP records),
                       'timestamp', 'start_date', 'end_date'
        Returns empty dict if file not found
    """
    filepath = get_data_file_path(constellation, "gp_history")
    if filepath is None or not filepath.exists():
        return {}
    
    try:
        with open(filepath, 'r', encoding='utf-8') as f:
            data = json.load(f)
        return data
    except Exception as e:
        print(f"Error loading orbit history for {constellation}: {e}")
        return {}


def history_timestamp(constellation: str) -> str | None:
    """When the history file was written: from its first bytes, as the files are tens of MB and a page asks each time."""
    path = get_data_file_path(constellation, "gp_history")
    try:
        with open(path, encoding="utf-8") as file:
            found = re.search(r'"timestamp":\s*"([^"]+)"', file.read(400))
    except (OSError, TypeError):
        return None
    return found and found.group(1)


def orbit_history_metadata(constellation: str) -> dict:
    """
    Get metadata about orbit history data.
    
    Args:
        constellation: 'navic', 'qzss', or 'beidou3'
    
    Returns:
        dict with 'timestamp', 'start_date', 'end_date', 'satellite_count', 'available'
    """
    data = load_orbit_history(constellation)
    
    if not data:
        return {
            'available': False,
            'timestamp': None,
            'start_date': None,
            'end_date': None,
            'satellite_count': 0
        }
    
    return {
        'available': True,
        'timestamp': data.get('timestamp', 'Unknown'),
        'start_date': data.get('start_date'),
        'end_date': data.get('end_date'),
        'satellite_count': len(data.get('satellites', {}))
    }


def save_orbit_history(constellation: str, satellite_data: dict, 
                              start_date: str, end_date: str) -> bool:
    """
    Save orbit history data to JSON.
    
    Args:
        constellation: 'navic', 'qzss', or 'beidou3'
        satellite_data: Dict mapping sat_name -> list of GP records (as dicts)
        start_date: Analysis start date (YYYY-MM-DD)
        end_date: Analysis end date (YYYY-MM-DD)
    
    Returns:
        True if successful, False otherwise
    """
    filepath = get_data_file_path(constellation, "gp_history")
    if filepath is None:
        return False

    try:
        data = {
            'constellation': constellation,
            'timestamp': datetime.now(timezone.utc).isoformat(),
            'start_date': start_date,
            'end_date': end_date,
            'satellites': satellite_data
        }
        
        filepath.parent.mkdir(parents=True, exist_ok=True)
        
        with open(filepath, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2)
        
        return True
    except Exception as e:
        print(f"Error saving GP history for {constellation}: {e}")
        return False


def format_timestamp_for_display(iso_timestamp: str) -> str:
    """
    Format an ISO timestamp for user-friendly display.
    
    Args:
        iso_timestamp: ISO format timestamp string
    
    Returns:
        Human-readable date string (e.g., "Jan 30, 2025")
    """
    if not iso_timestamp:
        return "Unknown"
    
    try:
        dt = datetime.fromisoformat(iso_timestamp.replace('Z', '+00:00'))
        return dt.strftime("%b %d, %Y")
    except Exception:
        return iso_timestamp[:10] if len(iso_timestamp) >= 10 else "Unknown"
