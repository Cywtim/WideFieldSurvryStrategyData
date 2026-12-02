"""Locate WideFieldSurvryStrategy on the Python path or beside this data repository."""
from pathlib import Path
import sys

# Allow either an installed engine or the two repositories checked out side by side.
try:
    from wfst_strategy import config, history, import_csv
except ModuleNotFoundError as exc:
    if exc.name != "wfst_strategy":
        raise
    sibling = Path(__file__).resolve().parents[2] / "WideFieldSurvryStrategy"
    if not (sibling / "wfst_strategy/__init__.py").is_file():
        raise SystemExit("Install WideFieldSurvryStrategy with this Python, or place its checkout beside the data directory.")
    sys.path.insert(0, str(sibling))
    from wfst_strategy import config, history, import_csv
