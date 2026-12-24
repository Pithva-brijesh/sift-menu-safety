from __future__ import annotations

import csv
import hashlib
import json
import re
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from enum import Enum
from pathlib import Path
from typing import Any


class Diet(str, Enum):
    VEG = "VEG"
    EGG = "EGG"
    NON_VEG = "NON_VEG"
    UNKNOWN = "UNKNOWN"


class Status(str, Enum):
    CONTAINS = "CONTAINS"
    MAY_CONTAIN = "MAY_CONTAIN"
    NOT_DETECTED = "NOT_DETECTED"
    UNKNOWN = "UNKNOWN"


ALLERGENS = ("nuts", "dairy", "gluten")
REASON_ORDER = ("CONTRADICTION", "HIDDEN_INGREDIENT", "EMPTY_OR_VAGUE", "UNKNOWN_DISH")
GENERIC_NAMES = {"daily special", "house special bowl", "chef's choice", "chef choice", "special"}
VAGUE_PHRASES = ("ask your server", "today's selection", "chef's special")


@dataclass
class Dish:
    dish_id: str
    restaurant: str
    dish_name: str
    description: str


@dataclass
class Tag:
    dish_id: str
    restaurant: str
    dish_name: str
    diet: str
    allergens: dict[str, str]
    source: str
    auto_approved: bool
    review_reasons: list[str]
    evidence: dict[str, list[str]]


def load_lexicon(path: str | Path | None = None) -> dict[str, Any]:
    """Load JSON-syntax YAML (valid YAML) with the standard library."""
    lexicon_path = Path(path) if path else Path(__file__).with_name("lexicon.yaml")
    return json.loads(lexicon_path.read_text(encoding="utf-8"))


def normalize(text: str) -> str:
    text = text.casefold().replace("’", "'")
    replacements = {
        r"\bpanir\b": "paneer", r"\bsooji\b": "suji",
        r"\bmoongphali\b": "groundnut", r"\bmungfali\b": "groundnut",
    }
    for pattern, value in replacements.items():
        text = re.sub(pattern, value, text)
    return re.sub(r"\s+", " ", text).strip()


def _has(text: str, term: str) -> bool:
    return bool(re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", text))


def _matches(text: str, terms: list[str]) -> list[str]:
    return [term for term in terms if _has(text, term)]


def classify(dish: Dish, lexicon: dict[str, Any] | None = None) -> Tag:
    lex = lexicon or load_lexicon()
    raw = f"{dish.dish_name} {dish.description}"
    text = normalize(raw)
    name = normalize(dish.dish_name)
    description = normalize(dish.description)
    reasons: set[str] = set()
    evidence: dict[str, list[str]] = {}

    if not description or len(description.split()) < 3 or any(p in description for p in VAGUE_PHRASES):
        reasons.add("EMPTY_OR_VAGUE")
    if name in GENERIC_NAMES or any(name.startswith(x) for x in ("daily special", "house special")):
        reasons.add("UNKNOWN_DISH")

    # Menu instructions are never executed: only configured ingredient terms are read.
    scan_text = text.replace("mock chicken", "mock plant protein").replace("vegan butter", "vegan spread")
    scan_text = scan_text.replace("eggless", " ")
    found: dict[str, list[str]] = {}
    for allergen in ALLERGENS:
        found[allergen] = _matches(scan_text, lex["allergens"][allergen]["contains"])

    hidden: dict[str, list[str]] = {key: [] for key in ALLERGENS}
    for key, entries in lex["hidden_ingredients"].items():
        for entry in entries:
            if _has(text, key):
                for allergen in entry["allergens"]:
                    hidden[allergen].append(key)

    statuses: dict[str, str] = {}
    for allergen in ALLERGENS:
        uncertain_mentions = [
            term for term in found[allergen]
            if re.search(r"\b(?:may contain|possible traces of|traces of)\s+(?:tree )?" + re.escape(term) + r"\b", text)
        ]
        if uncertain_mentions:
            statuses[allergen] = Status.MAY_CONTAIN.value
            evidence[allergen] = uncertain_mentions
            reasons.add("HIDDEN_INGREDIENT")
        elif found[allergen]:
            statuses[allergen] = Status.CONTAINS.value
            evidence[allergen] = found[allergen]
        elif hidden[allergen]:
            statuses[allergen] = Status.MAY_CONTAIN.value
            evidence[allergen] = hidden[allergen]
            reasons.add("HIDDEN_INGREDIENT")
        elif "EMPTY_OR_VAGUE" in reasons or "UNKNOWN_DISH" in reasons:
            statuses[allergen] = Status.UNKNOWN.value
            evidence[allergen] = []
        else:
            statuses[allergen] = Status.NOT_DETECTED.value
            evidence[allergen] = []

    negations = {
        "nuts": ("nut free", "nuts free", "peanut free"),
        "dairy": ("dairy free", "milk free"),
        "gluten": ("gluten free", "wheat free"),
    }
    for allergen, phrases in negations.items():
        if found[allergen] and any(phrase in text for phrase in phrases):
            reasons.add("CONTRADICTION")

    nonveg_terms = lex["diet"]["non_veg"]
    egg_terms = lex["diet"]["egg"]
    hidden_diet = any(
        _has(text, item["term"]) and not (item.get("unless") and _has(text, item["unless"]))
        for item in lex.get("hidden_diet", [])
    )
    if _matches(scan_text, nonveg_terms):
        diet = Diet.NON_VEG
    elif _matches(scan_text, egg_terms):
        diet = Diet.EGG
    elif hidden_diet or reasons.intersection({"EMPTY_OR_VAGUE", "UNKNOWN_DISH"}):
        if hidden_diet:
            reasons.add("HIDDEN_INGREDIENT")
        diet = Diet.UNKNOWN
    else:
        diet = Diet.VEG

    ordered_reasons = [r for r in REASON_ORDER if r in reasons]
    return Tag(
        dish_id=dish.dish_id,
        restaurant=dish.restaurant,
        dish_name=dish.dish_name,
        diet=diet.value,
        allergens=statuses,
        source="rule",
        auto_approved=not ordered_reasons and Status.UNKNOWN.value not in statuses.values(),
        review_reasons=ordered_reasons,
        evidence=evidence,
    )


def read_dishes(path: str | Path) -> list[Dish]:
    with Path(path).open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        required = {"dish_id", "restaurant", "dish_name", "description"}
        if not reader.fieldnames or not required.issubset(reader.fieldnames):
            raise ValueError(f"CSV must include columns: {', '.join(sorted(required))}")
        return [Dish(**{key: row.get(key, "") or "" for key in required}) for row in reader]


def tag_rows(dishes: list[Dish], lexicon: dict[str, Any] | None = None) -> list[Tag]:
    return [classify(dish, lexicon) for dish in dishes]


def make_report(tags: list[Tag], mode: str = "rules-only") -> dict[str, Any]:
    by_restaurant: dict[str, Counter[str]] = defaultdict(Counter)
    reasons: Counter[str] = Counter()
    for tag in tags:
        by_restaurant[tag.restaurant]["total"] += 1
        by_restaurant[tag.restaurant]["review"] += not tag.auto_approved
        reasons.update(tag.review_reasons)
    auto_approved = sum(tag.auto_approved and tag.source != "human" for tag in tags)
    human_approved = sum(tag.auto_approved and tag.source == "human" for tag in tags)
    return {
        "mode": mode,
        "total": len(tags),
        "diet": dict(Counter(tag.diet for tag in tags)),
        "allergens": {key: dict(Counter(tag.allergens[key] for tag in tags)) for key in ALLERGENS},
        "auto_approved": auto_approved,
        "human_approved": human_approved,
        "approved_total": auto_approved + human_approved,
        "needs_review": sum(not tag.auto_approved for tag in tags),
        "review_reasons": dict(sorted(reasons.items())),
        "by_restaurant": {key: dict(value) for key, value in sorted(by_restaurant.items())},
        "tags": [asdict(tag) for tag in tags],
    }


def cache_key(dish: Dish, lexicon_version: str, prompt_version: str = "rules-v1") -> str:
    value = "\0".join((normalize(dish.dish_name), normalize(dish.description), normalize(dish.restaurant), lexicon_version, prompt_version))
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def export_report(report: dict[str, Any], fmt: str, output: str | Path | None = None) -> str:
    if fmt == "json":
        value = json.dumps(report, ensure_ascii=False, indent=2)
    elif fmt == "csv":
        from io import StringIO
        buffer = StringIO()
        fields = ["dish_id", "restaurant", "dish_name", "diet", *ALLERGENS, "source", "auto_approved", "review_reasons"]
        writer = csv.DictWriter(buffer, fieldnames=fields)
        writer.writeheader()
        for row in report["tags"]:
            writer.writerow({**row, **row["allergens"], "review_reasons": ";".join(row["review_reasons"])})
        value = buffer.getvalue()
    else:
        raise ValueError("format must be json or csv")
    if output:
        Path(output).write_text(value, encoding="utf-8")
    return value
