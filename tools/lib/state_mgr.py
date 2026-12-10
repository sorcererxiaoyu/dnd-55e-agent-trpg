"""Campaign initialization, boot --bundle w/ truncation guard, snapshots/undo, checkpoint, search, and leak audit."""

from __future__ import annotations

import datetime as dt
import re
import shutil
import zipfile
from pathlib import Path
from typing import Any

from .paths import (
    CODEX_DIR,
    DOCS_DIR,
    HOMEBREW_DIR,
    LOGS_DIR,
    PUBLIC_STATE_DIR,
    ROOT_DIR,
    SECRET_STATE_DIR,
    SNAPSHOTS_DIR,
    STATE_DIR,
    ensure_dir,
    load_homebrew_packs,
    read_json,
    read_text,
    write_json,
    write_text,
)
from .query import sync_public_party
from .world_time import format_date_header

BOOT_END_MARKER = "[BOOT_BUNDLE_END_OK]"
DEFAULT_MAX_BOOT_CHARS = 28000


def init_campaign(force: bool = False) -> dict[str, Any]:
    """Initialize a clean, generic Forgotten Realms campaign workspace."""
    created: list[str] = []
    for d in (
        STATE_DIR,
        PUBLIC_STATE_DIR,
        SECRET_STATE_DIR,
        SECRET_STATE_DIR / "companions",
        SECRET_STATE_DIR / "npcs",
        SECRET_STATE_DIR / "relations",
        SECRET_STATE_DIR / "module",
        SECRET_STATE_DIR / "module" / "side_arcs",
        CODEX_DIR / "companions",
        CODEX_DIR / "locations",
        CODEX_DIR / "factions",
        LOGS_DIR,
        SNAPSHOTS_DIR,
    ):
        ensure_dir(d)

    def _seed_json(path: Path, payload: Any) -> None:
        if force or not path.exists():
            write_json(path, payload)
            created.append(str(path.relative_to(ROOT_DIR)))

    def _seed_text(path: Path, text: str) -> None:
        if force or not path.exists():
            write_text(path, text)
            created.append(str(path.relative_to(ROOT_DIR)))

    _seed_json(
        STATE_DIR / "world.json",
        {
            "campaign_name": "費倫冒險（未命名）",
            "time": {
                "year": 1,
                "day_of_year": 1,
                "period_index": 1,
                "campaign_day": 1,
                "minor_action_count": 0,
                "silent_minutes_acc": 0,
                "total_elapsed_minutes": 420,
                "weather_tick": 0,
                "offscreen_acc_days": 0,
                "tenday_acc_days": 0,
                "last_long_rest_minute": None,
            },
            "weather": {"state": "clear"},
            "current_location": {
                "id": "waterdeep_trade_ward",
                "name": "深水城・貿易區",
                "region_type": "metropolis",
                "env_note": "晨霧剛散、石板街漸起人聲",
            },
            "regions": {
                "waterdeep": {"name_zh": "深水城", "threat": 2, "prosperity": 8, "price_multiplier": 1.0, "fame": 0, "infamy": 0}
            },
            "active_timers": [],
            "resolved_encounters": [],
        },
    )

    _seed_json(
        STATE_DIR / "party.json",
        {
            "members": [
                {
                    "id": "pc_main",
                    "name": "未命名主角",
                    "symbol": "★",
                    "role": "pc",
                    "present": True,
                    "portrait": "",
                    "classes": [{"name": "戰士", "subclass": "", "level": 1, "hit_die": 10}],
                    "total_level": 1,
                    "xp": 0,
                    "ac": 16,
                    "hp": 12,
                    "hp_max": 12,
                    "temp_hp": 0,
                    "speed_ft": 30,
                    "exhaustion": 0,
                    "conditions": [],
                    "concentration": None,
                    "wearing_heavy_or_medium_armor": True,
                    "armor_donned": True,
                    "abilities": {"STR": 16, "DEX": 14, "CON": 14, "INT": 10, "WIS": 12, "CHA": 10},
                    "proficiencies": {"skills": ["athletics", "perception"], "tools": [], "saves": ["STR", "CON"]},
                    "hit_dice_20": {"origin_max_die": "d10", "growth_dice": [], "available_count": 1},
                    "spell_slots": {},
                    "spells_known": [],
                    "resources": {},
                    "attunement_max": 3,
                    "coins": {"pp": 0, "gp": 15, "ep": 0, "sp": 0, "cp": 0},
                    "pack_dropped": False,
                    "inventory": [
                        {"name": "長劍", "qty": 1, "weight_lb": 3.0, "equipped": True, "attuned": False, "in_backpack": False},
                        {"name": "口糧（日份）", "qty": 5, "weight_lb": 2.0, "equipped": False, "attuned": False, "in_backpack": True},
                        {"name": "水袋（滿）", "qty": 1, "weight_lb": 5.0, "equipped": False, "attuned": False, "in_backpack": True},
                        {"name": "火把", "qty": 5, "weight_lb": 1.0, "equipped": False, "attuned": False, "in_backpack": True},
                    ],
                    "teleport_sigils": [],
                    "debts": [],
                    "mounts": [],
                }
            ]
        },
    )

    _seed_json(
        STATE_DIR / "quests.json",
        {
            "active": [],
            "completed": [],
            "leads": [],
            "factions": {"豎琴手同盟": 0, "散塔林會": 0, "領主聯盟": 0, "聖手套騎士團": 0, "翡翠會": 0},
        },
    )

    _seed_json(PUBLIC_STATE_DIR / "combat.json", {"active": False, "round": 0, "turn_index": 0, "units": [], "grid": {"width": 12, "height": 12, "cells": []}, "log": []})
    _seed_json(SECRET_STATE_DIR / "world_clocks.json", {"scheduled_events": [], "doom_clocks": [], "ignored_hooks": []})
    _seed_json(SECRET_STATE_DIR / "relationships.json", {"pairs": {}, "npc_attitudes": {}})
    _seed_json(SECRET_STATE_DIR / "oracle_log.json", {"entries": []})
    _seed_json(SECRET_STATE_DIR / "death_saves.json", {"units": {}})
    _seed_text(STATE_DIR / "handoff_brief.md", "# 公開交接簡報（Handoff Brief）\n\n尚無劇情進度。請展開 Session 0 創角與開場。\n")
    _seed_text(SECRET_STATE_DIR / "dm_handoff.md", "# DM 機密交接簡報（DM Handoff）\n\n尚無幕後暗線紀錄。\n")
    _seed_text(SECRET_STATE_DIR / "module" / "divergence_log.md", "# 原著分岔日誌（Divergence Log）\n\n本團尚未偏離原著模組。\n")
    _seed_text(SECRET_STATE_DIR / "roster_index.md", "# NPC 全局速查表（Roster Index）\n\n| 代號 | 姓名 | 階層 | 所在地 | 備註 |\n| :--- | :--- | :--- | :--- | :--- |\n")
    _seed_text(LOGS_DIR / "campaign_index.md", "# 戰役編年史索引（Campaign Index）\n\n- 尚未記錄章節。\n")
    _seed_text(LOGS_DIR / "combat_log.md", "# 戰鬥公開紀錄（Combat Log）\n\n")

    sync_public_party()
    return {"status": "ok", "created": created}


def create_snapshot(label: str = "auto") -> dict[str, Any]:
    """Copy state/ and logs/ into snapshots/<timestamp>_<label>/ cleanly."""
    ensure_dir(SNAPSHOTS_DIR)
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    safe_label = re.sub(r"[^a-zA-Z0-9_\-\u4e00-\u9fff]+", "_", label).strip("_") or "auto"
    snap_id = f"{stamp}_{safe_label}"
    dest = SNAPSHOTS_DIR / snap_id
    if STATE_DIR.exists():
        shutil.copytree(STATE_DIR, dest / "state", dirs_exist_ok=True)
    else:
        ensure_dir(dest / "state")
    if LOGS_DIR.exists():
        shutil.copytree(LOGS_DIR, dest / "logs", dirs_exist_ok=True)
    else:
        ensure_dir(dest / "logs")
    # Retain at most 40 automatic snapshots (never purge named non-auto snapshots).
    autos = sorted([p for p in SNAPSHOTS_DIR.iterdir() if p.is_dir() and p.name.endswith("_auto")])
    for old in autos[:-40]:
        shutil.rmtree(old, ignore_errors=True)
    return {"snapshot_id": snap_id, "path": str(dest.relative_to(ROOT_DIR))}


def list_snapshots() -> list[str]:
    if not SNAPSHOTS_DIR.exists():
        return []
    return sorted([p.name for p in SNAPSHOTS_DIR.iterdir() if p.is_dir()], reverse=True)


def undo_snapshot(target_id: str | None = None) -> dict[str, Any]:
    """Always-permitted rollback to latest (or chosen) snapshot, preserving a pre-undo safety point."""
    snaps = [s for s in list_snapshots() if not s.endswith("_pre_undo")]
    if not snaps:
        raise RuntimeError("目前沒有任何可回滾的快照。")
    chosen = target_id if target_id else snaps[0]
    src_state = SNAPSHOTS_DIR / chosen / "state"
    src_logs = SNAPSHOTS_DIR / chosen / "logs"
    if not src_state.exists():
        raise FileNotFoundError(f"找不到指定快照：{chosen}")

    safety = create_snapshot("pre_undo")
    if STATE_DIR.exists():
        shutil.rmtree(STATE_DIR)
    shutil.copytree(src_state, STATE_DIR)
    if src_logs.exists():
        if LOGS_DIR.exists():
            shutil.rmtree(LOGS_DIR)
        shutil.copytree(src_logs, LOGS_DIR)
    sync_public_party()
    return {"restored": chosen, "safety_backup": safety["snapshot_id"]}


def save_checkpoint(public_note: str = "", dm_note: str = "", label: str = "checkpoint") -> dict[str, Any]:
    """Persist rolling handoff summaries & snapshot (vital for pure-banter turns & account handoff)."""
    ts = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    world = read_json(STATE_DIR / "world.json", {})
    header = format_date_header(world) if world.get("time") else ts
    if public_note.strip():
        cur_pub = read_text(STATE_DIR / "handoff_brief.md", "# 公開交接簡報\n")
        write_text(STATE_DIR / "handoff_brief.md", cur_pub.rstrip() + f"\n\n## [{ts}] {header}\n{public_note.strip()}\n")
    if dm_note.strip():
        cur_dm = read_text(SECRET_STATE_DIR / "dm_handoff.md", "# DM 機密交接簡報\n")
        write_text(SECRET_STATE_DIR / "dm_handoff.md", cur_dm.rstrip() + f"\n\n## [{ts}] {header}\n{dm_note.strip()}\n")
    sync_public_party()
    snap = create_snapshot(label)
    return {"status": "ok", "snapshot": snap, "time_header": header}


def build_boot_bundle(max_chars: int = DEFAULT_MAX_BOOT_CHARS) -> dict[str, Any]:
    """Single-shot DM boot bundle with stdout truncation safety valve + [BOOT_BUNDLE_END_OK]."""
    world = read_json(STATE_DIR / "world.json", {})
    party = read_json(STATE_DIR / "party.json", {"members": []})
    clocks = read_json(SECRET_STATE_DIR / "world_clocks.json", {})
    combat = read_json(PUBLIC_STATE_DIR / "combat.json", {"active": False})
    hb = load_homebrew_packs()
    sync_public_party(party, world)

    sections: list[tuple[str, str]] = []

    # Core summary (always kept inline in stdout)
    core_lines = [
        "# === BOOT BUNDLE: CORE STATE ===",
        format_date_header(world) if world.get("time") else "【尚未初始化世界，請執行 init】",
        f"戰鬥中: {'是（第 ' + str(combat.get('round', 0)) + ' 輪）' if combat.get('active') else '否'}",
        f"已熱載入自製內容: 子職 {len(hb['subclasses'])} / 法術 {len(hb['spells'])} / 裝備 {len(hb['items'])} / 伴生 {len(hb['companions'])}（錯誤 {len(hb['errors'])}）",
    ]
    for m in party.get("members", []):
        core_lines.append(
            f"  - {m.get('symbol', '◆')} {m['name']} ({m.get('role')}/{'在場' if m.get('present', True) else '不在場'}) "
            f"Lv.{m.get('total_level', 1)} HP {m['hp']}/{m['hp_max']} AC {m['ac']} 專注:{m.get('concentration') or '無'}"
        )
    sections.append(("CORE_SUMMARY", "\n".join(core_lines)))

    # High-priority documents packed in single call
    doc_candidates: list[tuple[str, Path]] = [
        ("STYLE_PROFILE", DOCS_DIR / "style_profile.md"),
        ("HANDOFF_BRIEF", STATE_DIR / "handoff_brief.md"),
        ("DM_HANDOFF", SECRET_STATE_DIR / "dm_handoff.md"),
        ("DIVERGENCE_LOG", SECRET_STATE_DIR / "module" / "divergence_log.md"),
        ("ROSTER_INDEX", SECRET_STATE_DIR / "roster_index.md"),
        ("CAMPAIGN_INDEX", LOGS_DIR / "campaign_index.md"),
    ]
    for title, path in doc_candidates:
        txt = read_text(path).strip()
        if txt:
            sections.append((title, f"# === {title} ({path.relative_to(ROOT_DIR)}) ===\n{txt}"))

    # Active companions codex + secret profiles + relationships + pairwise relation cards + module overview/index + current location
    mod_dir = SECRET_STATE_DIR / "module"
    mod_overview = mod_dir / "overview.md"
    if mod_overview.exists():
        ov_txt = read_text(mod_overview).strip()
        if ov_txt:
            sections.append(("MODULE_OVERVIEW", f"# === MODULE OVERVIEW ({mod_overview.relative_to(ROOT_DIR)}) ===\n{ov_txt}"))

    if mod_dir.exists():
        prep_lines: list[str] = []
        for mp in sorted(mod_dir.rglob("*.md")):
            if mp.name in ("overview.md", "divergence_log.md"):
                continue
            first_line = next((ln.strip() for ln in read_text(mp).splitlines() if ln.strip()), mp.stem)
            prep_lines.append(f"  - {mp.relative_to(ROOT_DIR)} — {first_line[:80]}")
        if prep_lines:
            sections.append(("MODULE_PREP_INDEX", "# === MODULE PREP INDEX (按需讀取，防交接漏讀既有備課卡) ===\n" + "\n".join(prep_lines)))

    loc_id = world.get("current_location", {}).get("id", "")
    if loc_id:
        loc_path = CODEX_DIR / "locations" / f"{loc_id}.md"
        if loc_path.exists():
            sections.append(("CURRENT_LOCATION", f"# === CURRENT LOCATION ===\n{read_text(loc_path).strip()}"))

    for m in party.get("members", []):
        if m.get("role") == "pc":
            continue
        cid = m.get("id", "")
        for label, p in (
            (f"COMPANION_PUBLIC:{cid}", CODEX_DIR / "companions" / f"{cid}.md"),
            (f"COMPANION_SECRET:{cid}", SECRET_STATE_DIR / "companions" / f"{cid}_secret.md"),
        ):
            if p.exists():
                sections.append((label, f"# === {label} ({p.relative_to(ROOT_DIR)}) ===\n{read_text(p).strip()}"))

    rel_json_path = SECRET_STATE_DIR / "relationships.json"
    if rel_json_path.exists():
        rel_txt = read_text(rel_json_path).strip()
        if rel_txt:
            sections.append(("RELATIONSHIPS_JSON", f"# === RELATIONSHIPS ({rel_json_path.relative_to(ROOT_DIR)}) ===\n{rel_txt}"))

    relations_dir = SECRET_STATE_DIR / "relations"
    if relations_dir.exists():
        for rp in sorted(relations_dir.glob("*.md")):
            r_txt = read_text(rp).strip()
            if r_txt:
                sections.append((f"RELATION_PAIR:{rp.stem}", f"# === RELATION PAIR: {rp.stem} ({rp.relative_to(ROOT_DIR)}) ===\n{r_txt}"))

    active_clocks = [c for c in clocks.get("doom_clocks", []) if not c.get("completed")]
    if active_clocks or clocks.get("scheduled_events"):
        clk_lines = ["# === ACTIVE WORLD CLOCKS ==="]
        for c in active_clocks:
            clk_lines.append(f"  - [陰謀鐘] {c.get('name')}: {c.get('current', 0)}/{c.get('max', 6)}")
        for e in clocks.get("scheduled_events", []):
            if not e.get("triggered"):
                clk_lines.append(f"  - [定點事件] Y{e.get('year')} D{e.get('day_of_year')}: {e.get('name')}")
        sections.append(("WORLD_CLOCKS", "\n".join(clk_lines)))

    # Truncation safety valve
    inline_parts: list[str] = []
    overflow_parts: list[str] = []
    used = 0
    reserve = 400
    for title, content in sections:
        if used + len(content) + 2 <= max_chars - reserve or not inline_parts:
            inline_parts.append(content)
            used += len(content) + 2
        else:
            overflow_parts.append(content)

    overflow_file: str | None = None
    if overflow_parts:
        spill_path = STATE_DIR / ".boot_overflow.md"
        write_text(spill_path, "\n\n".join(overflow_parts) + f"\n\n{BOOT_END_MARKER}\n")
        overflow_file = str(spill_path.relative_to(ROOT_DIR))
        inline_parts.append(
            f"# === OVERFLOW NOTICE ===\n"
            f"為防止終端機 stdout 截斷，其餘 {len(overflow_parts)} 個區塊已落盤至 `{overflow_file}`，請以 read_file 單次補讀。"
        )

    final_output = "\n\n".join(inline_parts) + f"\n\n[TOTAL_CHARS={used}] {BOOT_END_MARKER}"
    return {
        "output": final_output,
        "total_chars": used,
        "overflow_file": overflow_file,
        "homebrew_errors": hb["errors"],
    }


def search_records(keyword: str, public_only: bool = False, max_hits: int = 25) -> list[dict[str, Any]]:
    """Zero-LLM-call local full-text search across logs/, codex/, docs/, state/."""
    roots = [LOGS_DIR, CODEX_DIR, DOCS_DIR, PUBLIC_STATE_DIR]
    if not public_only:
        roots.append(STATE_DIR)
    seen: set[Path] = set()
    hits: list[dict[str, Any]] = []
    kw_lower = keyword.lower()

    for rdir in roots:
        if not rdir.exists():
            continue
        for p in sorted(rdir.rglob("*")):
            if not p.is_file() or p in seen or p.suffix.lower() not in (".md", ".json", ".txt"):
                continue
            if public_only and "dm_secret" in p.parts:
                continue
            seen.add(p)
            try:
                lines = p.read_text(encoding="utf-8", errors="ignore").splitlines()
            except OSError:
                continue
            for idx, line in enumerate(lines, 1):
                if kw_lower in line.lower():
                    hits.append({
                        "file": str(p.relative_to(ROOT_DIR)),
                        "line": idx,
                        "snippet": line.strip()[:160],
                    })
                    if len(hits) >= max_hits:
                        return hits
    return hits


def audit_public_release(forbidden_terms: list[str] | None = None) -> dict[str, Any]:
    """Scan all non-gitignored public files to confirm zero private campaign or local-path leakage.

    Automatically combines terms from:
    1) explicit `forbidden_terms` (if provided),
    2) optional local gitignored `data/homebrew/private/audit_terms.txt` (one term per line),
    3) metadata names auto-extracted from local `data/homebrew/private/**/*.json`.
    """
    terms: list[str] = list(forbidden_terms) if forbidden_terms else []
    priv_dir = HOMEBREW_DIR / "private"
    if priv_dir.exists():
        terms_file = priv_dir / "audit_terms.txt"
        if terms_file.exists():
            for ln in terms_file.read_text(encoding="utf-8", errors="ignore").splitlines():
                cleaned = ln.strip()
                if cleaned and not cleaned.startswith("#"):
                    terms.append(cleaned)
        for jp in sorted(priv_dir.rglob("*.json")):
            data = read_json(jp, {})
            if isinstance(data, dict):
                for field in ("name", "nickname", "owner", "exclusive_character", "bonded_partner", "soulbound_owner"):
                    val = data.get(field)
                    if isinstance(val, str) and len(val.strip()) >= 2:
                        terms.append(val.strip())
    terms = sorted(set(terms))
    ignored_prefixes = (
        "state/",
        "codex/",
        "logs/",
        "snapshots/",
        "data/homebrew/private/",
        "data/monsters/private/",
        "assets/portraits/private/",
        "docs/design_roadmap.md",
        ".git/",
    )
    findings: list[dict[str, Any]] = []
    scanned = 0
    for p in sorted(ROOT_DIR.rglob("*")):
        if not p.is_file():
            continue
        rel = str(p.relative_to(ROOT_DIR)).replace("\\", "/")
        if any(rel == pref.rstrip("/") or rel.startswith(pref) for pref in ignored_prefixes):
            continue
        if "__pycache__" in p.parts or p.suffix.lower() not in (".md", ".json", ".py", ".html", ".css", ".js", ".txt"):
            continue
        scanned += 1
        text = p.read_text(encoding="utf-8", errors="ignore")
        for idx, line in enumerate(text.splitlines(), 1):
            matched = [t for t in terms if t in line]
            if "/Users/" in line and rel != "tools/lib/state_mgr.py":
                matched.append("<local_absolute_path:/Users/>")
            if matched:
                findings.append({"file": rel, "line": idx, "terms": matched, "snippet": line.strip()[:120]})
    return {"clean": len(findings) == 0, "scanned_files": scanned, "checked_terms": terms, "findings": findings}


def export_public_zip(out_path: str | Path) -> dict[str, Any]:
    """Run leak audit first, then package strictly public files into a clean release zip without touching local saves."""
    audit = audit_public_release()
    if not audit["clean"]:
        return {"ok": False, "error": "公開防洩漏掃描未通過，已中止打包！", "audit": audit}

    ignored_prefixes = (
        "state/",
        "codex/",
        "logs/",
        "snapshots/",
        "data/homebrew/private/",
        "data/monsters/private/",
        "assets/portraits/private/",
        "docs/design_roadmap.md",
        ".git/",
        ".test_backup_tmp/",
    )
    dest = Path(out_path).expanduser().resolve()
    ensure_dir(dest.parent)
    included: list[str] = []
    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(ROOT_DIR.rglob("*")):
            if not p.is_file():
                continue
            rel = str(p.relative_to(ROOT_DIR)).replace("\\", "/")
            if any(rel == pref.rstrip("/") or rel.startswith(pref) for pref in ignored_prefixes):
                continue
            if "__pycache__" in p.parts or p.name == ".DS_Store" or p.suffix in (".pyc", ".pyo", ".tmp", ".bak"):
                continue
            zf.write(p, arcname=f"dnd_rp/{rel}")
            included.append(rel)

    return {"ok": True, "zip_path": str(dest), "file_count": len(included), "audit_scanned": audit["scanned_files"]}
