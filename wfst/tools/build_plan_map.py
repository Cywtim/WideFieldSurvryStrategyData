"""Rebuild the local WFST reference using the survey strategy package."""

import argparse
from pathlib import Path
import sys


WFST = Path(__file__).resolve().parents[1]


def build(output):
    try:
        from wfst_strategy.build_plan_map import build as build_reference
    except ModuleNotFoundError as exc:
        if exc.name != "wfst_strategy":
            raise
        checkout = WFST.parent.parent / "WideFieldSurvryStrategy"
        if not (checkout / "wfst_strategy/build_plan_map.py").is_file():
            raise ImportError("Install WideFieldSurvryStrategy with this Python or put its checkout on PYTHONPATH.") from exc
        sys.path.insert(0, str(checkout))
        from wfst_strategy.build_plan_map import build as build_reference

    build_reference(WFST, output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Rebuild the WFST nightly display map from its local archive.")
    parser.add_argument("--output", type=Path, default=WFST / "reference/sky/plan_map.npz")
    args = parser.parse_args()
    try:
        build(args.output)
    except (ImportError, OSError, ValueError, KeyError) as exc:
        parser.exit(2, f"build-plan-map: {exc}\n")
    print(args.output)
