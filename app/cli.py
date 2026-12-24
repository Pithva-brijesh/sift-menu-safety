from __future__ import annotations

import argparse
import json
from pathlib import Path

from .llm import OpenAICompatibleClient, SQLiteCache, tag_with_llm
from .tagger import export_report, load_lexicon, make_report, read_dishes, tag_rows


def main() -> None:
    parser = argparse.ArgumentParser(description="Safety-first menu tagging.")
    parser.add_argument("input", help="Input CSV with dish_id, restaurant, dish_name, description")
    parser.add_argument("--format", choices=("json", "csv"), default="json")
    parser.add_argument("--out", help="Write report to a file; otherwise print it")
    parser.add_argument("--mode", choices=("rules-only", "combined"), default="rules-only")
    parser.add_argument("--cache", default="tagger.sqlite3", help="SQLite LLM cache path")
    args = parser.parse_args()
    lexicon = load_lexicon()
    dishes = read_dishes(args.input)
    if args.mode == "combined":
        tags = tag_with_llm(dishes, OpenAICompatibleClient.from_env(), SQLiteCache(args.cache), lexicon)
    else:
        tags = tag_rows(dishes, lexicon)
    report = make_report(tags, mode=args.mode)
    rendered = export_report(report, args.format, args.out)
    if not args.out:
        print(rendered)
    else:
        print(json.dumps({key: value for key, value in report.items() if key != "tags"}, indent=2))


if __name__ == "__main__":
    main()
