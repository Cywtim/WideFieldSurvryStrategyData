"""Run the shared WFST adapter against this example's private archive."""
import os
from pathlib import Path
import runpy
import sys

root = Path(__file__).resolve().parents[1]
adapter = root / '../wfst' / "tools" / "rebuild_logs.py"
os.environ.setdefault("SURVEY_STRATEGY_PROFILE", str(root / "project.json"))
sys.path.insert(0, str(adapter.parent))
runpy.run_path(str(adapter), run_name="__main__")
