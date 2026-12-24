from __future__ import annotations

import argparse
import json
from pathlib import Path

from .tagger import export_report, load_lexicon, make_report, read_dishes, tag_rows


def main() -> None:
    parser = argparse.ArgumentParser(description="Safety-first menu tagging (rules-only mode).")
    parser.add_argument("input", help="Input CSV with dish_id, restaurant, dish_name, description")
    parser.add_argument("--format", choices=("json", "csv"), default="json")
    parser.add_argument("--out", help="Write report to a file; otherwise print it")
    args = parser.parse_args()
    lexicon = load_lexicon()
    tags = tag_rows(read_dishes(args.input), lexicon)
    report = make_report(tags)
    rendered = export_report(report, args.format, args.out)
    if not args.out:
        print(rendered)
    else:
        print(json.dumps({key: value for key, value in report.items() if key != "tags"}, indent=2))


if __name__ == "__main__":
    main()
