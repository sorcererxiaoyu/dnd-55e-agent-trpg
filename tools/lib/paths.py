"""Relative path resolution, atomic JSON I/O, and recursive homebrew hot-loader."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

# Project root resolved strictly via relative ancestry from this file.
ROOT_DIR = Path(__file__).resolve().parent.parent.parent
DATA_DIR = ROOT_DIR / "data"
TABLES_DIR = DATA_DIR / "tables"
HOMEBREW_DIR = DATA_DIR / "homebrew"
MONSTERS_DIR = DATA_DIR / "monsters"
DOCS_DIR = ROOT_DIR / "docs"
STATE_DIR = ROOT_DIR / "state"
PUBLIC_STATE_DIR = STATE_DIR / "public"
SECRET_STATE_DIR = STATE_DIR / "dm_secret"
CODEX_DIR = ROOT_DIR / "codex"
LOGS_DIR = ROOT_DIR / "logs"
SNAPSHOTS_DIR = ROOT_DIR / "snapshots"
TEMPLATES_DIR = ROOT_DIR / "templates"
WEB_DIR = ROOT_DIR / "web"
ASSETS_DIR = ROOT_DIR / "assets"


def ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def read_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def write_json(path: Path, data: Any) -> None:
    ensure_dir(path.parent)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    with tmp_path.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp_path, path)


def read_text(path: Path, default: str = "") -> str:
    if not path.exists():
        return default
    return path.read_text(encoding="utf-8")


def write_text(path: Path, content: str) -> None:
    ensure_dir(path.parent)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_text(content, encoding="utf-8")
    os.replace(tmp_path, path)


def load_table(filename: str) -> Any:
    path = TABLES_DIR / filename
    if not path.exists():
        raise FileNotFoundError(f"Missing required data table: {path.relative_to(ROOT_DIR)}")
    return read_json(path)


def load_homebrew_packs(homebrew_root: Path | None = None) -> dict[str, Any]:
    """Recursively load all JSON packs under data/homebrew/ (public + optional local private/)."""
    base = homebrew_root or HOMEBREW_DIR
    result: dict[str, Any] = {
        "subclasses": {},
        "spells": {},
        "items": {},
        "companions": {},
        "other": {},
        "loaded_files": [],
        "errors": [],
    }
    if not base.exists():
        return result

    for path in sorted(base.rglob("*.json")):
        rel = str(path.relative_to(base))
        parts = path.relative_to(base).parts
        category = "other"
        for cat in ("subclasses", "spells", "items", "companions"):
            if cat in parts:
                category = cat
                break
        try:
            payload = read_json(path)
            if not isinstance(payload, dict):
                raise ValueError("Top-level JSON value must be an object")
            if category == "spells" and isinstance(payload.get("spells"), list):
                for sp in payload["spells"]:
                    sid = sp.get("id") or sp.get("name")
                    if sid:
                        result["spells"][sid] = sp
                if "divine_realm" in payload:
                    result["other"][payload.get("collection_id", path.stem) + "_realm"] = payload["divine_realm"]
            else:
                entry_id = payload.get("id") or path.stem
                result[category][entry_id] = payload
            result["loaded_files"].append({
                "path": str(path.relative_to(ROOT_DIR)),
                "category": category,
                "is_private": "private" in parts,
                "rel": rel,
            })
        except Exception as exc:
            result["errors"].append({"path": str(path.relative_to(ROOT_DIR)), "error": str(exc)})
    return result


def load_monster_registry(monsters_root: Path | None = None) -> dict[str, Any]:
    """Recursively load locked monster/boss statblocks under data/monsters/ (public + optional local private/)."""
    base = monsters_root or MONSTERS_DIR
    monsters: dict[str, dict[str, Any]] = {}
    errors: list[dict[str, str]] = []
    if not base.exists():
        return {"monsters": monsters, "errors": errors}
    for path in sorted(base.rglob("*.json")):
        try:
            payload = read_json(path)
            if not isinstance(payload, dict):
                raise ValueError("Top-level monster JSON must be an object")
            if isinstance(payload.get("monsters"), list):
                for m in payload["monsters"]:
                    mid = m.get("id") or m.get("en_name") or m.get("name")
                    if mid:
                        monsters[str(mid)] = m
            else:
                mid = payload.get("id") or path.stem
                monsters[str(mid)] = payload
        except Exception as exc:
            errors.append({"path": str(path.relative_to(ROOT_DIR)), "error": str(exc)})
    return {"monsters": monsters, "errors": errors}
