"""D&D 2024 (5.5e) Character & Companion Creation Engine (Entry B: DM-assisted single-shot CLI)."""

from __future__ import annotations

import random
import re
from typing import Any

from .dice import ability_mod
from .paths import (
    CODEX_DIR,
    SECRET_STATE_DIR,
    STATE_DIR,
    ensure_dir,
    load_homebrew_packs,
    load_table,
    read_json,
    read_text,
    write_json,
    write_text,
)
from .progression import DIE_AVG, XP_THRESHOLDS_5_5E
from .query import compute_encumbrance, sync_public_party
from .state_mgr import create_snapshot, init_campaign
from .world_time import format_date_header

PARTY_PATH = STATE_DIR / "party.json"
WORLD_PATH = STATE_DIR / "world.json"
QUESTS_PATH = STATE_DIR / "quests.json"
ROSTER_PATH = SECRET_STATE_DIR / "roster_index.md"


def get_chargen_catalog() -> dict[str, Any]:
    """Return compact 2024 catalog + any hot-loaded homebrew subclasses for Session 0."""
    cfg = load_table("chargen_2024.json")
    hb = load_homebrew_packs()
    return {
        "ruleset": cfg["ruleset"],
        "stat_methods": ["standard_array", "point_buy", "rolled", "custom"],
        "standard_array": cfg["standard_array"],
        "point_buy_budget": cfg["point_buy"]["budget"],
        "species": {k: {"name_zh": v["name_zh"], "speed_ft": v["speed_ft"], "darkvision_ft": v["darkvision_ft"], "traits": v["traits"]} for k, v in cfg["species"].items()},
        "backgrounds": {k: {"name_zh": v["name_zh"], "ability_options": v["ability_options"], "origin_feat": v["origin_feat"], "skills": v["skills"]} for k, v in cfg["backgrounds"].items()},
        "origin_feats": {k: v["name_zh"] for k, v in cfg["origin_feats"].items()},
        "classes": {k: {"name_zh": v["name_zh"], "hit_die": v["hit_die"], "caster_type": v["caster_type"], "primary": v["primary"], "lv1_features": v["lv1_features"]} for k, v in cfg["classes"].items()},
        "homebrew_subclasses": {
            sid: {"name": s.get("name", sid), "base_class": s.get("base_class", ""), "min_level": s.get("min_level", 3)}
            for sid, s in hb.get("subclasses", {}).items()
        },
        "starting_locations": {k: {"name": v["name"], "region_type": v["region_type"]} for k, v in cfg["starting_locations"].items()},
        "opening_modes": ["sandbox", "module", "custom"],
    }


def roll_ability_scores_4d6k3(rng: random.Random | None = None) -> dict[str, Any]:
    """True-random 4d6 drop lowest x 6 with full transparent breakdown."""
    r = rng or random.SystemRandom()
    sets: list[dict[str, Any]] = []
    totals: list[int] = []
    for i in range(1, 7):
        dice = sorted([r.randint(1, 6) for _ in range(4)], reverse=True)
        kept = dice[:3]
        dropped = dice[3]
        total = sum(kept)
        totals.append(total)
        sets.append({
            "index": i,
            "rolls": dice,
            "kept": kept,
            "dropped": dropped,
            "total": total,
            "formula": f"4d6({', '.join(map(str, dice))}) 去 {dropped} = {total}",
        })
    return {
        "method": "rolled_4d6k3",
        "sets": sets,
        "totals_sorted_desc": sorted(totals, reverse=True),
        "grand_sum": sum(totals),
        "note": "請將這 6 組數值自由分配至 STR/DEX/CON/INT/WIS/CHA，再套用 2024 背景加值（+2/+1 或 +1/+1/+1）。",
    }


def validate_and_apply_abilities(
    method: str,
    base_scores: dict[str, int],
    bg_bonuses: dict[str, int] | None,
    bg_meta: dict[str, Any],
    cfg: dict[str, Any],
) -> dict[str, int]:
    abilities_order = cfg["abilities"]
    if set(base_scores.keys()) != set(abilities_order):
        raise ValueError(f"六維必須完整包含 {abilities_order}")

    scores = {k: int(base_scores[k]) for k in abilities_order}
    bonuses = {k: int(v) for k, v in (bg_bonuses or {}).items() if int(v) != 0}

    if method == "standard_array":
        if sorted(scores.values(), reverse=True) != sorted(cfg["standard_array"], reverse=True):
            raise ValueError(f"標準數列必須剛好使用 {cfg['standard_array']}，目前為 {sorted(scores.values(), reverse=True)}")
    elif method == "point_buy":
        pb = cfg["point_buy"]
        cost_sum = 0
        for ab, val in scores.items():
            if val < pb["min_score"] or val > pb["max_score"]:
                raise ValueError(f"27 點購點法基礎屬性須介於 {pb['min_score']}～{pb['max_score']}，{ab}={val} 不合法")
            cost_sum += int(pb["costs"][str(val)])
        if cost_sum != int(pb["budget"]):
            raise ValueError(f"27 點購點法總花費必須為 {pb['budget']} 點，目前為 {cost_sum} 點")
    elif method == "rolled":
        for ab, val in scores.items():
            if not (3 <= val <= 18):
                raise ValueError(f"實骰基礎屬性須介於 3～18，{ab}={val} 不合法")
    elif method == "custom":
        for ab, val in scores.items():
            if not (3 <= val <= 30):
                raise ValueError(f"自訂屬性須介於 3～30，{ab}={val} 不合法")
    else:
        raise ValueError(f"不支援的屬性決定法：{method}")

    if bonuses:
        vals_sorted = sorted(bonuses.values(), reverse=True)
        if method != "custom" and vals_sorted not in ([2, 1], [1, 1, 1]):
            raise ValueError(f"2024 背景屬性加值必須為 (+2, +1) 或 (+1, +1, +1)，目前為 {bonuses}")
        allowed_opts = set(bg_meta.get("ability_options", abilities_order))
        for ab, add in bonuses.items():
            if ab not in abilities_order:
                raise ValueError(f"無效的屬性名稱：{ab}")
            if method != "custom" and ab not in allowed_opts:
                raise ValueError(f"背景【{bg_meta['name_zh']}】可選屬性僅限 {sorted(allowed_opts)}，不含 {ab}（若需自由加值請改選 custom 背景）")
            scores[ab] += add
            if method != "custom" and scores[ab] > 20:
                raise ValueError(f"套用背景加值後 {ab}={scores[ab]} 超過 1 級上限 20")

    return scores


def _slugify_id(name: str, fallback: str) -> str:
    ascii_only = re.sub(r"[^a-zA-Z0-9_]+", "_", name.strip().lower()).strip("_")
    return ascii_only if ascii_only else fallback


def _compute_starting_ac(
    cls_meta: dict[str, Any],
    armor_meta: dict[str, Any] | None,
    has_shield: bool,
    abilities: dict[str, int],
) -> int:
    dex_m = ability_mod(abilities["DEX"])
    if armor_meta:
        base = int(armor_meta["base_ac"])
        cap = armor_meta["dex_cap"]
        dex_part = dex_m if cap is None else min(dex_m, int(cap))
        ac = base + dex_part
    elif cls_meta.get("unarmored_ac") == "DEX+CON":
        ac = 10 + dex_m + ability_mod(abilities["CON"])
    elif cls_meta.get("unarmored_ac") == "DEX+WIS":
        ac = 10 + dex_m + ability_mod(abilities["WIS"])
    else:
        ac = 10 + dex_m
    if has_shield:
        ac += 2
    return ac


def _build_spell_slots(caster_type: str, level: int, cfg: dict[str, Any]) -> dict[str, dict[str, int]]:
    if caster_type == "none":
        return {}
    tbl = cfg["spell_slots_tables"].get(caster_type, {})
    lv_key = str(min(20, max(1, level)))
    raw = tbl.get(lv_key, {})
    return {slv: {"current": cnt, "max": cnt} for slv, cnt in raw.items()}


def create_character(spec: dict[str, Any]) -> dict[str, Any]:
    """Validate & create a 2024 (5.5e) PC or Companion, persisting to state/, codex/, and public HUD."""
    if not PARTY_PATH.exists() or not WORLD_PATH.exists():
        init_campaign(force=False)
    create_snapshot("before_chargen")

    cfg = load_table("chargen_2024.json")
    hb = load_homebrew_packs()
    party = read_json(PARTY_PATH, {"members": []})
    world = read_json(WORLD_PATH, {})
    quests = read_json(QUESTS_PATH, {"active": [], "completed": [], "leads": [], "factions": {}})

    role = str(spec.get("role", "pc")).lower()
    if role not in ("pc", "companion"):
        raise ValueError("role 必須為 'pc' 或 'companion'")

    name = str(spec.get("name", "")).strip()
    if not name:
        raise ValueError("角色姓名（name）不可為空")

    species_id = str(spec.get("species", "human")).lower()
    if species_id not in cfg["species"]:
        raise ValueError(f"不支援的物種：{species_id}（可選：{list(cfg['species'].keys())}）")
    sp_meta = cfg["species"][species_id]

    bg_id = str(spec.get("background", "wayfarer")).lower()
    if bg_id not in cfg["backgrounds"]:
        raise ValueError(f"不支援的背景：{bg_id}（可選：{list(cfg['backgrounds'].keys())}）")
    bg_meta = cfg["backgrounds"][bg_id]

    cls_id = str(spec.get("class", "fighter")).lower()
    if cls_id not in cfg["classes"]:
        raise ValueError(f"不支援的職業：{cls_id}（可選：{list(cfg['classes'].keys())}）")
    cls_meta = cfg["classes"][cls_id]

    level = int(spec.get("level", 1))
    if not (1 <= level <= 20):
        raise ValueError("創角起始等級（level）須介於 1～20（21+ 級請用 levelup 傳奇突破）")

    # Ability scores validation
    method = str(spec.get("stat_method", "standard_array")).lower()
    abilities = validate_and_apply_abilities(method, spec["abilities"], spec.get("background_bonuses"), bg_meta, cfg)

    # Origin Feats validation (background feat + Human extra feat)
    origin_feats: list[str] = []
    if bg_meta.get("origin_feat"):
        origin_feats.append(bg_meta["origin_feat"])
    for extra_f in spec.get("origin_feats", []):
        fid = str(extra_f).lower()
        if fid not in cfg["origin_feats"]:
            raise ValueError(f"未知的起源專長：{fid}")
        if fid not in origin_feats:
            origin_feats.append(fid)
    max_origin_feats = 1 + int(sp_meta.get("extra_origin_feat", 0))
    if method != "custom" and len(origin_feats) > max_origin_feats:
        raise ValueError(f"物種【{sp_meta['name_zh']}】起始最多持有 {max_origin_feats} 個起源專長，目前為 {origin_feats}")

    # Optional subclass (check homebrew prerequisites if matched)
    subclass_name = str(spec.get("subclass", "")).strip()
    if subclass_name and subclass_name in hb.get("subclasses", {}):
        hb_sub = hb["subclasses"][subclass_name]
        req_ab = hb_sub.get("prerequisite_min_ability", {})
        for ab_k, min_v in req_ab.items():
            if abilities.get(ab_k, 0) < int(min_v):
                raise ValueError(f"自製子職【{hb_sub.get('name', subclass_name)}】前置要求 {ab_k} ≥ {min_v}，目前僅 {abilities.get(ab_k, 0)}")

    # Exact 4.1 HP & 20-Slot Hit Die calculation
    hit_die = int(cls_meta["hit_die"])
    con_mod = ability_mod(abilities["CON"])
    hp_per_lv_bonus = int(sp_meta.get("hp_per_level_bonus", 0))
    for fid in origin_feats:
        hp_per_lv_bonus += int(cfg["origin_feats"][fid].get("hp_per_level_bonus", 0))
    hp_lv1 = max(1, hit_die + con_mod + hp_per_lv_bonus)
    hp_growth = (level - 1) * max(1, DIE_AVG[hit_die] + con_mod + hp_per_lv_bonus)
    hp_max = hp_lv1 + hp_growth

    # Armor, shield, weapon & starter supplies
    armor_id = spec.get("armor", cls_meta.get("default_armor"))
    armor_meta = cfg["armors"].get(armor_id) if armor_id else None
    has_shield = bool(spec.get("shield", False))
    ac = _compute_starting_ac(cls_meta, armor_meta, has_shield, abilities)
    wearing_heavy_or_med = bool(armor_meta and armor_meta.get("heavy_or_medium", False))

    inventory: list[dict[str, Any]] = []
    if armor_meta:
        inventory.append({
            "name": armor_meta["name_zh"],
            "qty": 1,
            "weight_lb": armor_meta["weight_lb"],
            "equipped": True,
            "attuned": False,
            "in_backpack": False,
        })
    if has_shield:
        inventory.append({"name": "盾牌", "qty": 1, "weight_lb": 6.0, "equipped": True, "attuned": False, "in_backpack": False})

    weapon_ids = spec.get("weapons")
    if weapon_ids is None:
        weapon_ids = [cls_meta["default_weapon"]] if cls_meta.get("default_weapon") else []
    for wid in weapon_ids:
        wmeta = cfg["weapons"].get(wid)
        if wmeta:
            inventory.append({
                "name": wmeta["name_zh"],
                "qty": 1,
                "weight_lb": wmeta["weight_lb"],
                "equipped": True,
                "attuned": False,
                "in_backpack": False,
                "public_notes": f"{wmeta['damage']} {wmeta['type']}｜精通: {wmeta['mastery']}",
            })

    # Standard survival kit
    for item in (
        {"name": "口糧（日份）", "qty": 5, "weight_lb": 2.0, "equipped": False, "attuned": False, "in_backpack": True},
        {"name": "水袋（滿）", "qty": 1, "weight_lb": 5.0, "equipped": False, "attuned": False, "in_backpack": True},
        {"name": "火把", "qty": 5, "weight_lb": 1.0, "equipped": False, "attuned": False, "in_backpack": True},
    ):
        inventory.append(item)

    for extra_it in spec.get("extra_items", []):
        inventory.append(extra_it)

    # Skills & tools
    skills = sorted(set(list(bg_meta.get("skills", [])) + [str(s) for s in spec.get("skills", [])]))
    tools = sorted(set(([bg_meta["tool"]] if bg_meta.get("tool") else []) + [str(t) for t in spec.get("tools", [])]))

    char_id = str(spec.get("id") or ("pc_main" if role == "pc" else f"ally_{_slugify_id(name, str(len(party['members']) + 1))}"))
    symbol = str(spec.get("symbol") or ("★" if role == "pc" else "◇"))
    starting_gp = int(spec.get("starting_gp", bg_meta.get("starting_gp", 50)))
    pb = int(cfg["proficiency_bonus_by_level"][str(level)])

    member_obj: dict[str, Any] = {
        "id": char_id,
        "name": name,
        "symbol": symbol,
        "role": role,
        "present": bool(spec.get("present", True)),
        "portrait": str(spec.get("portrait", "")),
        "species": sp_meta["name_zh"],
        "species_id": species_id,
        "background": bg_meta["name_zh"],
        "background_id": bg_id,
        "origin_feats": [cfg["origin_feats"][f]["name_zh"] for f in origin_feats],
        "appearance": str(spec.get("appearance", "")),
        "personality_hook": str(spec.get("personality_hook", "")),
        "classes": [{"name": cls_meta["name_zh"], "class_id": cls_id, "subclass": subclass_name, "level": level, "hit_die": hit_die}],
        "total_level": level,
        "proficiency_bonus": pb,
        "xp": int(spec.get("xp", XP_THRESHOLDS_5_5E.get(level, 0))),
        "ac": ac,
        "hp": hp_max,
        "hp_max": hp_max,
        "temp_hp": 0,
        "speed_ft": int(sp_meta["speed_ft"]),
        "darkvision_ft": int(sp_meta["darkvision_ft"]),
        "exhaustion": 0,
        "conditions": [],
        "concentration": None,
        "wearing_heavy_or_medium_armor": wearing_heavy_or_med,
        "armor_donned": wearing_heavy_or_med,
        "abilities": abilities,
        "proficiencies": {"skills": skills, "tools": tools, "saves": cls_meta["saves"]},
        "hit_dice_20": {
            "origin_max_die": f"d{hit_die}",
            "growth_dice": [f"d{hit_die}"] * (level - 1),
            "available_count": level,
        },
        "spell_slots": _build_spell_slots(cls_meta["caster_type"], level, cfg),
        "spells_known": list(spec.get("spells_known", [])),
        "resources": {},
        "attunement_max": 3,
        "coins": {"pp": 0, "gp": starting_gp, "ep": 0, "sp": 0, "cp": 0},
        "pack_dropped": False,
        "inventory": inventory,
        "teleport_sigils": list(spec.get("teleport_sigils", [])),
        "debts": [],
        "mounts": [],
    }

    # Insert or replace existing member with same id (or replace placeholder '未命名主角' for PC)
    members = party.setdefault("members", [])
    replaced = False
    for idx, existing in enumerate(members):
        if existing.get("id") == char_id or (role == "pc" and existing.get("name") == "未命名主角"):
            members[idx] = member_obj
            replaced = True
            break
    if not replaced:
        members.append(member_obj)

    # Companion file scaffolding (Codex public + DM secret + roster index)
    scaffolded_files: list[str] = []
    if role == "companion":
        pub_path = CODEX_DIR / "companions" / f"{char_id}.md"
        sec_path = SECRET_STATE_DIR / "companions" / f"{char_id}_secret.md"
        ensure_dir(pub_path.parent)
        ensure_dir(sec_path.parent)
        pub_md = (
            f"---\nid: {char_id}\nname: {name}\nsymbol: {symbol}\nkeys: [{name}]\nportrait: {member_obj['portrait']}\n---\n\n"
            f"# {symbol}【{name}】公開人物誌\n\n"
            f"- **物種／職業**：{sp_meta['name_zh']}｜{cls_meta['name_zh']}（{bg_meta['name_zh']}）\n"
            f"- **外觀與第一印象**：{member_obj['appearance'] or '（待初見補完）'}\n"
            f"- **外顯習慣與性格印象**：{member_obj['personality_hook'] or '（待互動補完）'}\n"
        )
        sec_md = (
            f"# {symbol}【{name}】DM 機密心理檔\n\n"
            f"## 內在矛盾與核心驅動\n- {member_obj['personality_hook'] or '（待補完）'}\n\n"
            f"## 語氣錨點與負面語法約束\n- 語氣特徵：（待補完）\n- 負面語法約束（絕不會這樣說）：（待補完）\n\n"
            f"## 當前第一人稱內心獨白\n> （待首次互動後撰寫）\n\n"
            f"## 交互雷區與隱藏動機\n- （待補完）\n"
        )
        write_text(pub_path, pub_md)
        write_text(sec_path, sec_md)
        scaffolded_files.extend([f"codex/companions/{char_id}.md", f"state/dm_secret/companions/{char_id}_secret.md"])

        roster = read_text(ROSTER_PATH, "# NPC 全局速查表（Roster Index）\n\n| 代號 | 姓名 | 階層 | 所在地 | 備註 |\n| :--- | :--- | :--- | :--- | :--- |\n")
        if f"| {char_id} |" not in roster:
            write_text(ROSTER_PATH, roster.rstrip() + f"\n| {char_id} | {name} | Tier 3（隊友） | 隨隊 | {sp_meta['name_zh']} {cls_meta['name_zh']} |\n")

    # PC starting location + opening mode + sandbox leads seeding
    opening_info: dict[str, Any] = {}
    if role == "pc":
        loc_key = str(spec.get("starting_location", "")).lower()
        opening_mode = str(spec.get("opening_mode", "sandbox")).lower()
        if loc_key in cfg["starting_locations"]:
            loc = cfg["starting_locations"][loc_key]
            world["current_location"] = {
                "id": loc["id"],
                "name": loc["name"],
                "region_type": loc["region_type"],
                "env_note": loc["env_note"],
            }
            world.setdefault("regions", {})[loc["region_key"]] = {
                "name_zh": loc["region_name_zh"],
                "threat": loc["threat"],
                "prosperity": loc["prosperity"],
                "price_multiplier": loc["price_multiplier"],
                "fame": 0,
                "infamy": 0,
            }
        elif spec.get("custom_location_name"):
            world["current_location"] = {
                "id": _slugify_id(spec["custom_location_name"], "custom_start"),
                "name": spec["custom_location_name"],
                "region_type": spec.get("region_type", "frontier_town"),
                "env_note": spec.get("env_note", ""),
            }

        world["opening_mode"] = opening_mode
        if spec.get("campaign_name"):
            world["campaign_name"] = str(spec["campaign_name"])

        if opening_mode == "sandbox" and not quests.get("leads"):
            enc_leads = load_table("encounters.json").get("contract_leads", {})
            rtype = world.get("current_location", {}).get("region_type", "metropolis")
            pool = enc_leads.get(rtype, enc_leads.get("metropolis", []))
            quests["leads"] = list(pool[:3])

        opening_info = {
            "opening_mode": opening_mode,
            "location": world.get("current_location"),
            "seeded_leads_count": len(quests.get("leads", [])),
            "time_header": format_date_header(world) if world.get("time") else "",
        }

    write_json(PARTY_PATH, party)
    write_json(WORLD_PATH, world)
    write_json(QUESTS_PATH, quests)
    sync_public_party(party, world)

    enc = compute_encumbrance(member_obj)
    return {
        "ok": True,
        "member": {
            "id": char_id,
            "name": name,
            "role": role,
            "species": sp_meta["name_zh"],
            "background": bg_meta["name_zh"],
            "class": cls_meta["name_zh"],
            "subclass": subclass_name,
            "level": level,
            "proficiency_bonus": pb,
            "abilities": abilities,
            "hp_max": hp_max,
            "ac": ac,
            "speed_ft": member_obj["speed_ft"],
            "origin_feats": member_obj["origin_feats"],
            "spell_slots": member_obj["spell_slots"],
            "hit_dice_20": member_obj["hit_dice_20"],
            "encumbrance": enc,
        },
        "opening": opening_info,
        "scaffolded_files": scaffolded_files,
    }
