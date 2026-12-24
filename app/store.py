from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .tagger import Dish, Tag, normalize


def text_hash(dish: Dish) -> str:
    value = "\0".join((normalize(dish.restaurant), normalize(dish.dish_name), normalize(dish.description)))
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


class MenuStore:
    def __init__(self, path: str | Path):
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS dishes (
                    dish_id TEXT PRIMARY KEY, restaurant TEXT NOT NULL, dish_name TEXT NOT NULL,
                    description TEXT NOT NULL, text_hash TEXT NOT NULL, tag_json TEXT NOT NULL,
                    override_json TEXT, updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS audit_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, dish_id TEXT NOT NULL,
                    old_value TEXT NOT NULL, new_value TEXT NOT NULL, created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, mode TEXT NOT NULL, total INTEGER NOT NULL,
                    needs_review INTEGER NOT NULL, created_at TEXT NOT NULL
                );
            """)

    def connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        return db

    @staticmethod
    def _tag(row: sqlite3.Row) -> dict[str, Any]:
        return json.loads(row["tag_json"])

    def save_run(self, dishes: list[Dish], tags: list[Tag], mode: str) -> dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        saved: list[dict[str, Any]] = []
        with self.connect() as db:
            for dish, tag in zip(dishes, tags):
                digest = text_hash(dish)
                old = db.execute("SELECT text_hash, override_json FROM dishes WHERE dish_id=?", (dish.dish_id,)).fetchone()
                override = json.loads(old["override_json"]) if old and old["override_json"] else None
                if not old or old["text_hash"] != digest:
                    override = None
                final_tag = override or asdict(tag)
                db.execute("""INSERT INTO dishes VALUES (?,?,?,?,?,?,?,?)
                    ON CONFLICT(dish_id) DO UPDATE SET restaurant=excluded.restaurant,
                    dish_name=excluded.dish_name, description=excluded.description,
                    text_hash=excluded.text_hash, tag_json=excluded.tag_json,
                    override_json=excluded.override_json, updated_at=excluded.updated_at""",
                    (dish.dish_id, dish.restaurant, dish.dish_name, dish.description, digest,
                     json.dumps(final_tag, ensure_ascii=False), json.dumps(override, ensure_ascii=False) if override else None, now))
                saved.append(final_tag)
            ids = [dish.dish_id for dish in dishes]
            if ids:
                marks = ",".join("?" for _ in ids)
                db.execute(f"DELETE FROM dishes WHERE dish_id NOT IN ({marks})", ids)
            else:
                db.execute("DELETE FROM dishes")
            report = {"total": len(saved), "needs_review": sum(not item["auto_approved"] for item in saved)}
            cursor = db.execute("INSERT INTO runs(mode,total,needs_review,created_at) VALUES (?,?,?,?)",
                                (mode, report["total"], report["needs_review"], now))
            report["run_id"] = cursor.lastrowid
        return report

    def get_all(self) -> list[dict[str, Any]]:
        with self.connect() as db:
            rows = db.execute("SELECT tag_json FROM dishes").fetchall()
        return [json.loads(row["tag_json"]) for row in rows]

    def dish_rows(self) -> list[dict[str, Any]]:
        with self.connect() as db:
            rows = db.execute("SELECT * FROM dishes").fetchall()
        return [{**json.loads(row["tag_json"]), "description": row["description"], "text_hash": row["text_hash"]} for row in rows]

    def latest_run(self) -> dict[str, Any] | None:
        with self.connect() as db:
            row = db.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 1").fetchone()
        return dict(row) if row else None

    def audit(self, limit: int = 100) -> list[dict[str, Any]]:
        with self.connect() as db:
            rows = db.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [{"id": row["id"], "dish_id": row["dish_id"], "old_value": json.loads(row["old_value"]),
                 "new_value": json.loads(row["new_value"]), "created_at": row["created_at"]} for row in rows]

    def decide(self, dish_id: str, action: str, diet: str | None = None,
               allergens: dict[str, str] | None = None) -> dict[str, Any]:
        with self.connect() as db:
            row = db.execute("SELECT * FROM dishes WHERE dish_id=?", (dish_id,)).fetchone()
            if row is None:
                raise KeyError(dish_id)
            old = json.loads(row["tag_json"])
            new = dict(old)
            if action == "edit":
                new["diet"] = diet
                new["allergens"] = allergens
            new.update(source="human", auto_approved=True, review_reasons=[])
            stamp = datetime.now(timezone.utc).isoformat()
            value = json.dumps(new, ensure_ascii=False)
            db.execute("UPDATE dishes SET tag_json=?, override_json=?, updated_at=? WHERE dish_id=?",
                       (value, value, stamp, dish_id))
            db.execute("INSERT INTO audit_log(dish_id,old_value,new_value,created_at) VALUES (?,?,?,?)",
                       (dish_id, json.dumps(old, ensure_ascii=False), value, stamp))
        return new

    def identical_group(self, dish_ids: list[str]) -> bool:
        if not dish_ids or len(set(dish_ids)) != len(dish_ids):
            return False
        with self.connect() as db:
            rows = db.execute(f"SELECT text_hash FROM dishes WHERE dish_id IN ({','.join('?' for _ in dish_ids)})", dish_ids).fetchall()
        return len(rows) == len(dish_ids) and len({row["text_hash"] for row in rows}) == 1
