from __future__ import annotations

import csv
import io
import os
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from pydantic import BaseModel, Field

from .llm import OpenAICompatibleClient, SQLiteCache, tag_with_llm
from .store import MenuStore
from .tagger import ALLERGENS, Dish, export_report, load_lexicon, make_report, read_dishes, tag_rows

ROOT = Path(__file__).resolve().parents[1]
ALLOWED_DIET = {"VEG", "EGG", "NON_VEG", "UNKNOWN"}
ALLOWED_STATUS = {"CONTAINS", "MAY_CONTAIN", "NOT_DETECTED", "UNKNOWN"}


class RunRequest(BaseModel):
    mode: Literal["rules-only", "combined"] = "rules-only"
    csv_text: str | None = None


class DecisionRequest(BaseModel):
    action: Literal["approve", "edit"]
    diet: str | None = None
    allergens: dict[str, str] | None = None


class BulkDecisionRequest(DecisionRequest):
    dish_ids: list[str] = Field(min_length=1, max_length=100)


def _parse_csv(text: str) -> list[Dish]:
    reader = csv.DictReader(io.StringIO(text))
    required = {"dish_id", "restaurant", "dish_name", "description"}
    if not reader.fieldnames or not required.issubset(reader.fieldnames):
        raise ValueError("CSV must include dish_id, restaurant, dish_name, and description columns")
    rows = [Dish(**{key: row.get(key, "") or "" for key in required}) for row in reader]
    if len({row.dish_id for row in rows}) != len(rows):
        raise ValueError("dish_id values must be unique within a run")
    return rows


def _risk(row: dict) -> tuple[int, str, str]:
    a = row["allergens"]
    if a["nuts"] in ("CONTAINS", "MAY_CONTAIN"):
        level = 0
    elif a["nuts"] == "UNKNOWN":
        level = 1
    elif a["dairy"] in ("CONTAINS", "MAY_CONTAIN"):
        level = 2
    elif a["gluten"] in ("CONTAINS", "MAY_CONTAIN"):
        level = 3
    else:
        level = 4
    return level, row["restaurant"].casefold(), row["dish_name"].casefold()


def create_app(db_path: str | Path | None = None, cache_path: str | Path | None = None) -> FastAPI:
    store = MenuStore(db_path or os.getenv("APP_DB_PATH", str(ROOT / "data" / "menu_guard.sqlite3")))
    cache_file = cache_path or os.getenv("LLM_CACHE_PATH", str(ROOT / "data" / "llm_cache.sqlite3"))
    lexicon = load_lexicon()
    app = FastAPI(title="Sift Menu Safety", version="1.0.0")
    app.state.store = store
    app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                       allow_methods=["*"], allow_headers=["*"])

    def current_report() -> dict:
        latest = store.latest_run()
        return make_report_from_rows(store.get_all(), latest["mode"] if latest else "rules-only")

    @app.get("/api/health")
    def health():
        return {"ok": True, "mode": (store.latest_run() or {}).get("mode", "rules-only")}

    @app.get("/api/dashboard")
    def dashboard():
        report = current_report()
        report.pop("tags", None)
        report["run"] = store.latest_run()
        return report

    @app.post("/api/run")
    def run_tagging(request: RunRequest):
        try:
            content = request.csv_text
            if content is None:
                content = (ROOT / "data" / "dishes.csv").read_text(encoding="utf-8-sig")
            dishes = _parse_csv(content)
            if request.mode == "combined":
                tags = tag_with_llm(dishes, OpenAICompatibleClient.from_env(), SQLiteCache(cache_file), lexicon)
            else:
                tags = tag_rows(dishes, lexicon)
            saved = store.save_run(dishes, tags, request.mode)
            return {**saved, "mode": request.mode}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/dishes")
    def dishes(q: str = "", diet: str | None = None, review: bool | None = None,
               limit: int = Query(default=500, ge=1, le=5000)):
        rows = store.dish_rows()
        query = q.casefold().strip()
        if query:
            rows = [row for row in rows if query in " ".join((row["restaurant"], row["dish_name"], row["description"])).casefold()]
        if diet:
            rows = [row for row in rows if row["diet"] == diet]
        if review is not None:
            rows = [row for row in rows if (not row["auto_approved"]) == review]
        return {"items": rows[:limit], "total": len(rows)}

    @app.get("/api/review")
    def review_queue():
        rows = [row for row in store.dish_rows() if not row["auto_approved"]]
        return {"items": sorted(rows, key=_risk), "total": len(rows)}

    def validate_decision(action: str, diet: str | None, allergens: dict[str, str] | None) -> None:
        if action == "edit":
            if diet not in ALLOWED_DIET or not allergens or set(allergens) != set(ALLERGENS):
                raise HTTPException(status_code=422, detail="Edit requires a valid diet and all three allergen statuses")
            if any(value not in ALLOWED_STATUS for value in allergens.values()):
                raise HTTPException(status_code=422, detail="Invalid allergen status")

    @app.post("/api/review/{dish_id}/decision")
    def decide(dish_id: str, request: DecisionRequest):
        validate_decision(request.action, request.diet, request.allergens)
        try:
            return store.decide(dish_id, request.action, request.diet, request.allergens)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Dish not found") from exc

    @app.post("/api/review/bulk")
    def decide_bulk(request: BulkDecisionRequest):
        validate_decision(request.action, request.diet, request.allergens)
        if not store.identical_group(request.dish_ids):
            raise HTTPException(status_code=400, detail="Bulk decisions require dishes with identical restaurant and menu text")
        return {"items": [store.decide(item, request.action, request.diet, request.allergens) for item in request.dish_ids]}

    @app.get("/api/customer")
    def customer_preview(diet: str | None = None, allergen: str | None = None):
        if diet and diet not in {"VEG", "EGG", "NON_VEG"}:
            raise HTTPException(status_code=422, detail="Invalid diet filter")
        if allergen and allergen not in ALLERGENS:
            raise HTTPException(status_code=422, detail="Invalid allergen filter")
        rows = [row for row in store.dish_rows() if row["auto_approved"] and row["source"] in ("rule", "rule+llm", "human")]
        if diet:
            rows = [row for row in rows if row["diet"] == diet]
        if allergen:
            rows = [row for row in rows if row["allergens"][allergen] == "NOT_DETECTED"]
        return {"items": rows, "total": len(rows), "label": "Not detected", "notice": "If you have an allergy, confirm ingredients and cross-contact with the restaurant."}

    @app.get("/api/report")
    def report(format: Literal["json", "csv"] = "json"):
        data = current_report()
        rendered = export_report(data, format)
        media = "application/json" if format == "json" else "text/csv"
        return Response(rendered, media_type=media, headers={"Content-Disposition": f"attachment; filename=menu-report.{format}"})

    @app.get("/api/audit")
    def audit(limit: int = Query(default=100, ge=1, le=500)):
        return {"items": store.audit(limit)}

    web_dist = ROOT / "web" / "dist"
    if web_dist.exists():
        from fastapi.staticfiles import StaticFiles
        app.mount("/", StaticFiles(directory=web_dist, html=True), name="web")
    return app


def make_report_from_rows(rows: list[dict], mode: str) -> dict:
    from .tagger import Tag
    tags = [Tag(**{key: row[key] for key in Tag.__dataclass_fields__}) for row in rows]
    return make_report(tags, mode)


app = create_app()
