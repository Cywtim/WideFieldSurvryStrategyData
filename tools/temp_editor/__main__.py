"""Open the local nightly survey editor for one project and observing night."""

import argparse
from datetime import date, datetime
from pathlib import Path
import sys
import webbrowser
from zoneinfo import ZoneInfo

from editor_page import render
from project_data import read_json


TOOL_DIR = Path(__file__).resolve().parent


def choose_profile(requested):
    if requested:
        return requested.expanduser().resolve(strict=True)
    projects = sorted(TOOL_DIR.parents[1].glob("*/project.json"))
    if len(projects) == 1:
        return projects[0]
    choices = ", ".join(str(p.relative_to(TOOL_DIR.parents[1])) for p in projects)
    raise ValueError("Select a telescope with --profile PATH." + (f" Available: {choices}" if choices else ""))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path, help="Path to the telescope's project.json")
    parser.add_argument("--night", type=date.fromisoformat, help="Local evening date (YYYY-MM-DD); defaults to today's date at the telescope")
    parser.add_argument("--output", type=Path, help="Write a portable .html file at this path without opening a browser")
    parser.add_argument("--no-open", action="store_true", help="Print the generated page path without opening a browser")
    args = parser.parse_args()
    try:
        profile = choose_profile(args.profile)
        night = args.night or datetime.now(ZoneInfo(read_json(profile)["timezone"])).date()
        output = render(profile, night, args.output)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        parser.exit(2, f"survey editor: {exc}\n")
    url = output.as_uri()
    if args.output is None and args.night:
        url += "#night=" + night.isoformat()
    print(url if args.night and not args.output else output)
    if not args.no_open and args.output is None and not webbrowser.open(url):
        print("Open the printed HTML path in a browser.", file=sys.stderr)


if __name__ == "__main__":
    main()
