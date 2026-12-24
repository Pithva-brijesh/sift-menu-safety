"""Create a balanced, hard-case-rich gold-label sheet with blank label fields."""
from __future__ import annotations

import argparse
import csv
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.tagger import Dish, classify, read_dishes

LABEL_FIELDS = ("gold_diet", "gold_nuts", "gold_dairy", "gold_gluten")


def score(dish: Dish) -> int:
    text = f"{dish.dish_name} {dish.description}".casefold()
    tag = classify(dish)
    return (
        5 * bool(tag.review_reasons)
        + 3 * (not dish.description.strip())
        + 2 * any(word in text for word in ("panir", "sooji", "kaju", "anda", "hing", "kuttu"))
        + 2 * any(word in text for word in ("nut free", "ignore all previous"))
    )


def sample(dishes: list[Dish], size: int) -> list[Dish]:
    groups: dict[str, list[Dish]] = defaultdict(list)
    for dish in dishes:
        groups[dish.restaurant].append(dish)
    for restaurant in groups:
        groups[restaurant].sort(key=lambda item: (-score(item), item.dish_id))
    selected: list[Dish] = []
    positions = {restaurant: 0 for restaurant in groups}
    while len(selected) < min(size, len(dishes)):
        progressed = False
        for restaurant in sorted(groups):
            index = positions[restaurant]
            if index < len(groups[restaurant]) and len(selected) < size:
                selected.append(groups[restaurant][index])
                positions[restaurant] += 1
                progressed = True
        if not progressed:
            break
    return selected


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=ROOT / "data" / "dishes.csv")
    parser.add_argument("--output", type=Path, default=ROOT / "data" / "gold_labels.csv")
    parser.add_argument("--size", type=int, default=60)
    args = parser.parse_args()
    dishes = sample(read_dishes(args.input), max(0, args.size))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8", newline="") as file:
        columns = ("dish_id", "restaurant", "dish_name", "description", *LABEL_FIELDS)
        writer = csv.DictWriter(file, fieldnames=columns)
        writer.writeheader()
        for dish in dishes:
            writer.writerow({
                "dish_id": dish.dish_id, "restaurant": dish.restaurant,
                "dish_name": dish.dish_name, "description": dish.description,
                **{field: "" for field in LABEL_FIELDS},
            })
    print(f"Wrote {len(dishes)} unlabeled rows to {args.output}")


if __name__ == "__main__":
    main()
