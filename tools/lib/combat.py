"""D&D 5.5e Combat Engine: Full Open Official Stat Blocks, 2024 Initiative, Z-axis 5-10-5, Lethality, & Batch Early Stop."""

from __future__ import annotations

import copy
import random
from typing import Any

from .dice import ability_mod, roll_d20, roll_expr
from .paths import (
    LOGS_DIR,
    PUBLIC_STATE_DIR,
    SECRET_STATE_DIR,
    STATE_DIR,
    load_monster_registry,
    read_json,
    read_text,
    write_json,
    write_text,
)
from .query import compute_wound_tier, sync_public_party

PUBLIC_COMBAT_PATH = PUBLIC_STATE_DIR / "combat.json"
SECRET_COMBAT_PATH = SECRET_STATE_DIR / "combat_secret.json"
DEATH_SAVES_PATH = SECRET_STATE_DIR / "death_saves.json"
COMBAT_LOG_PATH = LOGS_DIR / "combat_log.md"
PARTY_PATH = STATE_DIR / "party.json"

SPELLBOOK_AUTHORITY_LINE = (
    "【法術庫權限：以上僅為顯性威脅示例，場上所有施法者皆不限制於這些，"
    "戰鬥中須隨時從其完整官方準備法術表調用反制、防禦與控場法術】"
)

WEAPON_MASTERIES_2024 = {
    "cleave": "順勢斬（命中後可對相鄰 5 呎內另一目標追加一次不加屬性調整值的近戰攻擊，每回合 1 次）",
    "graze": "擦傷（失手時仍造成等同於攻擊屬性調整值的傷害）",
    "push": "推撞（命中大型以下目標可將其直線推離至多 10 呎）",
    "topple": "擊倒（目標須過體質豁免 DC=8+PB+攻屬，失敗倒地）",
    "sap": "削弱（目標下一次攻擊檢定承受劣勢）",
    "slow": "減速（命中降低目標速度 10 呎至你下回合開始）",
    "vex": "擾亂（命中使你對該目標下一次攻擊檢定具優勢）",
    "nick": "輕巧連擊（輕型武器額外攻擊併入主動作，不佔附贈動作，每回合 1 次）",
}


def distance_5_10_5_ft(p1: tuple[int, int, int], p2: tuple[int, int, int]) -> int:
    """Exact 2D/3D 5-10-5 grid distance in feet (coords in 5-ft cells: x, y, z_cells)."""
    dx = abs(int(p1[0]) - int(p2[0]))
    dy = abs(int(p1[1]) - int(p2[1]))
    dz = abs(int(p1[2]) - int(p2[2]))
    a, b, c = sorted([dx, dy, dz], reverse=True)
    return 5 * (a + (b // 2) + (c // 2))


def check_cover(grid: dict[str, Any], p1: tuple[int, int, int], p2: tuple[int, int, int]) -> dict[str, Any]:
    """3D line-of-sight sampling against grid obstacles ('half', 'three_quarters', 'full')."""
    obstacles: dict[tuple[int, int], dict[str, Any]] = {}
    for cell in grid.get("cells", []):
        if cell.get("cover") in ("half", "three_quarters", "full"):
            obstacles[(int(cell["x"]), int(cell["y"]))] = cell

    steps = max(abs(p2[0] - p1[0]), abs(p2[1] - p1[1]), abs(p2[2] - p1[2]), 1) * 2
    worst_rank = 0
    rank_map = {"none": 0, "half": 1, "three_quarters": 2, "full": 3}
    ac_bonus = {0: 0, 1: 2, 2: 5, 3: 999}
    label_map = {0: "無遮蔽", 1: "半遮蔽 (+2 AC/敏豁)", 2: "四分之三遮蔽 (+5 AC/敏豁)", 3: "全遮蔽（阻擋視線與目標）"}

    for i in range(1, steps):
        t = i / steps
        sx = int(round(p1[0] + (p2[0] - p1[0]) * t))
        sy = int(round(p1[1] + (p2[1] - p1[1]) * t))
        sz_ft = (p1[2] + (p2[2] - p1[2]) * t) * 5.0
        if (sx, sy) == (p1[0], p1[1]) or (sx, sy) == (p2[0], p2[1]):
            continue
        obs = obstacles.get((sx, sy))
        if obs:
            obs_base_ft = float(obs.get("elevation_ft", 0))
            obs_top_ft = obs_base_ft + float(obs.get("height_ft", 10))
            if obs_base_ft <= sz_ft <= obs_top_ft:
                r = rank_map.get(obs["cover"], 0)
                if r > worst_rank:
                    worst_rank = r

    return {
        "cover": ["none", "half", "three_quarters", "full"][worst_rank],
        "ac_and_dex_save_bonus": ac_bonus[worst_rank],
        "blocked": worst_rank == 3,
        "label_zh": label_map[worst_rank],
    }


def calc_fall_damage(drop_ft: int, rng: random.Random | None = None) -> dict[str, Any]:
    dice_count = min(20, max(0, int(drop_ft) // 10))
    if dice_count <= 0:
        return {"drop_ft": drop_ft, "damage": 0, "prone": False, "formula": "落差不足 10 呎，無摔落傷害"}
    res = roll_expr(f"{dice_count}d6", rng=rng)
    return {"drop_ft": drop_ft, "damage": res["total"], "prone": res["total"] > 0, "formula": f"摔落 {drop_ft} 呎：{res['formula']} 鈍擊（倒地）"}


def _append_combat_log(line: str) -> None:
    cur = read_text(COMBAT_LOG_PATH, "# 戰鬥公開紀錄（Combat Log）\n\n")
    write_text(COMBAT_LOG_PATH, cur.rstrip() + f"\n- {line}\n")


def _normalize_spellcasting(raw: dict[str, Any] | None) -> dict[str, Any] | None:
    """Normalize spellcasting block and automatically deduct precast_buffs slots at combat start."""
    if not raw:
        return None
    sc = copy.deepcopy(raw)
    slots: dict[str, dict[str, int]] = {}
    for lv, val in (sc.get("slots") or {}).items():
        k = str(lv)
        if isinstance(val, dict):
            slots[k] = {"current": int(val.get("current", val.get("max", 0))), "max": int(val.get("max", val.get("current", 0)))}
        else:
            cnt = int(val)
            slots[k] = {"current": cnt, "max": cnt}
    sc["slots"] = slots

    # Automatically deduct precast permanent/pre-combat buffs so casters never get free slots!
    deducted_notes: list[str] = []
    for buff in sc.get("precast_buffs") or []:
        if isinstance(buff, dict) and buff.get("slot_level") is not None:
            slv = str(buff["slot_level"])
            bname = buff.get("name", f"{slv}環常駐")
            if slv in slots and slots[slv]["current"] > 0:
                slots[slv]["current"] -= 1
                deducted_notes.append(f"{bname}(已預扣{slv}環)")
    if deducted_notes:
        sc["precast_deducted_notes"] = deducted_notes
    return sc


def _normalize_equipment(raw_list: list[Any] | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for item in raw_list or []:
        if isinstance(item, str):
            out.append({"name": item})
        elif isinstance(item, dict):
            it = copy.deepcopy(item)
            if "charges_max" in it and "charges_current" not in it:
                it["charges_current"] = int(it["charges_max"])
            out.append(it)
    return out


def _normalize_legendary(raw: dict[str, Any] | int | None, kind: str) -> dict[str, Any] | None:
    if raw is None:
        return None
    if isinstance(raw, int):
        if raw <= 0:
            return None
        return {"current": raw, "max": raw} if kind == "res" else {"current": raw, "max": raw, "options": []}
    d = copy.deepcopy(raw)
    mx = int(d.get("max", d.get("current", 0)))
    if mx <= 0:
        return None
    d["max"] = mx
    d["current"] = int(d.get("current", mx))
    return d


def format_unit_open_statblock(u: dict[str, Any]) -> str:
    """Render the clean full-open combat stat block card for a visible unit."""
    en_part = f"{u['en_name']}｜" if u.get("en_name") else ""
    cr_part = f"CR {u['cr']}｜" if u.get("cr") is not None else ""
    src_part = f"［{u['source_basis']}］" if u.get("source_basis") else ""
    spd = u.get("speed_desc") or f"{u.get('speed_ft', 30)} 呎"
    senses = f"｜{u['senses']}" if u.get("senses") else ""
    header = f"**◆ {u['name']}**（{en_part}{cr_part}先攻 {u['initiative']}｜{spd}{senses}）{src_part}"
    lines = [header]

    # 防禦
    ac_src = f"（{u['ac_source']}）" if u.get("ac_source") else ""
    def_parts = [f"AC {u['ac']}{ac_src}", f"HP {u['hp']}/{u['hp_max']}"]
    if u.get("key_saves"):
        def_parts.append(f"豁免 {u['key_saves']}")
    if u.get("vulnerabilities"):
        def_parts.append(f"易傷：{'、'.join(u['vulnerabilities'])}")
    if u.get("resistances"):
        def_parts.append(f"抗性：{'、'.join(u['resistances'])}")
    if u.get("immunities"):
        def_parts.append(f"免疫：{'、'.join(u['immunities'])}")
    if u.get("condition_immunities"):
        def_parts.append(f"狀態免疫：{'、'.join(u['condition_immunities'])}")
    lines.append(f"- **防禦：** {'｜'.join(def_parts)}")

    # 裝備（無則省略）
    eq = u.get("equipment") or []
    if eq:
        eq_strs = []
        for it in eq:
            s = it.get("name", "")
            if "charges_max" in it:
                s += f"（充能 {it.get('charges_current', it['charges_max'])}/{it['charges_max']}）"
            if it.get("notes"):
                s += f" [{it['notes']}]"
            eq_strs.append(s)
        lines.append(f"- **裝備：** {'｜'.join(eq_strs)}")

    # 威脅
    attacks = u.get("attacks") or []
    if attacks:
        lines.append(f"- **威脅：** {'｜'.join(attacks)}")

    # 特性（無則省略）
    traits = u.get("traits") or []
    if traits:
        lines.append(f"- **特性：** {'｜'.join(traits)}")

    # 施法（非施法者省略）
    sc = u.get("spellcasting")
    if sc:
        sc_parts = []
        if sc.get("dc") is not None:
            atk_s = f" (法術攻擊 {int(sc['attack']):+d})" if sc.get("attack") is not None else ""
            sc_parts.append(f"法術 DC {sc['dc']}{atk_s}")
        if sc.get("signature_threats"):
            sc_parts.append("代表性威脅：" + "、".join(sc["signature_threats"]))
        slots = sc.get("slots") or {}
        if slots:
            sl_str = " / ".join(f"{lv}環 {v['current']}/{v['max']}" for lv, v in sorted(slots.items(), key=lambda x: int(x[0])))
            sc_parts.append(f"法術位：{sl_str}")
        if sc.get("daily_uses"):
            sc_parts.append("每日次數：" + "、".join(sc["daily_uses"]))
        if sc.get("precast_deducted_notes"):
            sc_parts.append("戰前常駐：" + "、".join(sc["precast_deducted_notes"]))
        lines.append(f"- **施法：** {'｜'.join(sc_parts)}")

    # 傳奇（無則省略）
    lres = u.get("legendary_resistances")
    lact = u.get("legendary_actions")
    if lres or lact:
        leg_parts = []
        if lres:
            leg_parts.append(f"傳奇抗性 ({lres['current']}/{lres['max']} 日)")
        if lact:
            opts = "；".join(lact.get("options") or [])
            opt_txt = f"：{opts}" if opts else ""
            leg_parts.append(f"傳奇動作 (每輪 {lact['current']}/{lact['max']} 點{opt_txt})")
        lines.append(f"- **傳奇：** {'｜'.join(leg_parts)}")

    return "\n".join(lines)


def render_opening_statblocks(units: list[dict[str, Any]]) -> str:
    """Render all visible enemies' full-open cards + single Spellbook Authority line + Initiative Order."""
    visible = [u for u in units if not u.get("hidden", False)]
    enemies = [u for u in visible if u.get("side") == "enemy"]
    blocks: list[str] = [format_unit_open_statblock(e) for e in enemies]

    has_caster = any(bool(u.get("spellcasting")) for u in visible)
    if has_caster and blocks:
        blocks.append(SPELLBOOK_AUTHORITY_LINE)

    order_lines = ["---", "**【行動順位表（2024 擲骰先攻）】**"]
    for i, u in enumerate(visible, 1):
        side_tag = "主角" if u["side"] == "pc" else ("盟友" if u["side"] == "ally" else "敵方")
        order_lines.append(f"{i}. {u['symbol']} **{u['name']}**（{side_tag}｜先攻 {u['initiative']}｜HP {u['hp']}/{u['hp_max']}）")
    blocks.append("\n".join(order_lines))
    return "\n\n".join(blocks)


def _sync_public_combat(secret: dict[str, Any]) -> dict[str, Any]:
    """Project secret combat state into spoiler-free state/public/combat.json (full open stats for visible enemies!)."""
    pub_units: list[dict[str, Any]] = []
    for u in secret.get("units", []):
        if u.get("hidden", False):
            continue
        pub_units.append({
            "id": u["id"],
            "name": u["name"],
            "en_name": u.get("en_name", ""),
            "cr": u.get("cr"),
            "source_basis": u.get("source_basis", ""),
            "code": u.get("code", u["name"][:2]),
            "side": u.get("side", "enemy"),
            "symbol": u.get("symbol", "◆"),
            "portrait": u.get("portrait", ""),
            "x": u.get("x", 0),
            "y": u.get("y", 0),
            "z": u.get("z", 0),
            "ac": u.get("ac", 10),
            "ac_source": u.get("ac_source", ""),
            "hp": u.get("hp", 0),
            "hp_max": u.get("hp_max", 1),
            "temp_hp": u.get("temp_hp", 0),
            "exhaustion": u.get("exhaustion", 0),
            "wound_tier": compute_wound_tier(u.get("hp", 0), u.get("hp_max", 1)) if u.get("alive", True) else ("即死／陣亡"),
            "initiative": u.get("initiative", 0),
            "speed_ft": u.get("speed_ft", 30),
            "movement_left_ft": u.get("movement_left_ft", u.get("speed_ft", 30)),
            "action_used": u.get("action_used", False),
            "bonus_action_used": u.get("bonus_action_used", False),
            "reaction_used": u.get("reaction_used", False),
            "spell_slot_spent_this_turn": u.get("spell_slot_spent_this_turn", False),
            "concentration": u.get("concentration"),
            "conditions": u.get("conditions", []),
            "vulnerabilities": u.get("vulnerabilities", []),
            "resistances": u.get("resistances", []),
            "immunities": u.get("immunities", []),
            "condition_immunities": u.get("condition_immunities", []),
            "equipment": u.get("equipment", []),
            "spellcasting": u.get("spellcasting"),
            "legendary_resistances": u.get("legendary_resistances"),
            "legendary_actions": u.get("legendary_actions"),
            "flying": u.get("z", 0) > 0,
            "alive": u.get("alive", True),
        })
    pub_grid = {
        "width": secret.get("grid", {}).get("width", 12),
        "height": secret.get("grid", {}).get("height", 12),
        "cells": [
            {k: v for k, v in c.items() if k not in ("secret_trap", "trap_dc", "trap_damage")}
            for c in secret.get("grid", {}).get("cells", [])
            if not c.get("hidden_until_detected", False)
        ],
        "fog_zones": secret.get("grid", {}).get("fog_zones", []),
    }
    pub = {
        "active": secret.get("active", False),
        "encounter_id": secret.get("encounter_id", ""),
        "round": secret.get("round", 0),
        "turn_index": secret.get("turn_index", 0),
        "current_unit_id": secret.get("current_unit_id", ""),
        "grid": pub_grid,
        "units": pub_units,
        "log": secret.get("log", [])[-60:],
    }
    write_json(PUBLIC_COMBAT_PATH, pub)
    return pub


def start_combat(
    encounter_id: str,
    units: list[dict[str, Any]],
    grid: dict[str, Any] | None = None,
    rng: random.Random | None = None,
) -> dict[str, Any]:
    """Initialize encounter with 2024 rolled initiative, locked monster registry hydration, & full open stat blocks."""
    monster_reg = load_monster_registry()["monsters"]
    rolled_units: list[dict[str, Any]] = []
    init_lines: list[str] = []
    audit_warnings: list[str] = []

    for idx, raw_u in enumerate(units):
        u = copy.deepcopy(raw_u)
        mid = u.get("monster_id")
        if mid and mid in monster_reg:
            base_m = copy.deepcopy(monster_reg[mid])
            base_m.update(u)
            u = base_m

        side = u.get("side", "enemy")
        dex_mod = int(u.get("dex_mod", ability_mod(u.get("dex", 10))))
        init_bonus = int(u.get("init_bonus", 0))
        surprised = bool(u.get("surprised", False))
        ambusher = bool(u.get("ambusher", False))
        if "initiative" in u and u["initiative"] is not None:
            init_val = int(u["initiative"])
            init_formula = f"指定先攻 {init_val}"
        else:
            r = roll_d20(dex_mod + init_bonus, advantage=ambusher, disadvantage=surprised, rng=rng)
            init_val = r["total"]
            init_formula = r["formula"]

        if side == "enemy" and not u.get("source_basis"):
            audit_warnings.append(f"敵方單位【{u.get('name', idx+1)}】未填 source_basis（建議標註官方原版或基於官方某怪骨架微調）。")

        entry = {
            "id": u.get("id", f"u{idx+1}"),
            "name": u["name"],
            "en_name": u.get("en_name", ""),
            "cr": u.get("cr"),
            "source_basis": u.get("source_basis", ""),
            "code": u.get("code", (u["name"][:2] if u["name"].isascii() else f"{'P' if side=='pc' else 'A' if side=='ally' else 'E'}{idx+1}")),
            "side": side,
            "symbol": u.get("symbol", "★" if side == "pc" else "◆"),
            "portrait": u.get("portrait", ""),
            "x": int(u.get("x", 0)),
            "y": int(u.get("y", 0)),
            "z": int(u.get("z", 0)),
            "ac": int(u.get("ac", 12)),
            "ac_source": u.get("ac_source", ""),
            "hp": int(u.get("hp", 20)),
            "hp_max": int(u.get("hp_max", u.get("hp", 20))),
            "temp_hp": int(u.get("temp_hp", 0)),
            "exhaustion": int(u.get("exhaustion", 0)),
            "dex_mod": dex_mod,
            "con_save_mod": int(u.get("con_save_mod", 0)),
            "key_saves": u.get("key_saves", ""),
            "senses": u.get("senses", ""),
            "speed_ft": int(u.get("speed_ft", 30)),
            "speed_desc": u.get("speed_desc", ""),
            "movement_left_ft": int(u.get("speed_ft", 30)),
            "reach_ft": int(u.get("reach_ft", 5)),
            "initiative": init_val,
            "hidden": bool(u.get("hidden", False)),
            "has_shield_spell": bool(u.get("has_shield_spell", False)),
            "has_counterspell": bool(u.get("has_counterspell", False)),
            "vulnerabilities": list(u.get("vulnerabilities", [])),
            "resistances": list(u.get("resistances", [])),
            "immunities": list(u.get("immunities", [])),
            "condition_immunities": list(u.get("condition_immunities", [])),
            "equipment": _normalize_equipment(u.get("equipment")),
            "attacks": list(u.get("attacks", [])),
            "traits": list(u.get("traits", [])),
            "spellcasting": _normalize_spellcasting(u.get("spellcasting")),
            "legendary_resistances": _normalize_legendary(u.get("legendary_resistances"), "res"),
            "legendary_actions": _normalize_legendary(u.get("legendary_actions"), "act"),
            "action_used": False,
            "bonus_action_used": False,
            "reaction_used": False,
            "spell_slot_spent_this_turn": False,
            "disengaged": False,
            "concentration": u.get("concentration"),
            "conditions": list(u.get("conditions", [])),
            "alive": True,
        }
        rolled_units.append(entry)
        if not entry["hidden"]:
            init_lines.append(f"{entry['name']}：{init_formula}")

    # Tie-breaker: initiative desc -> dex_mod desc -> PC priority -> Ally -> Enemy
    side_prio = {"pc": 2, "ally": 1, "enemy": 0}
    rolled_units.sort(key=lambda x: (x["initiative"], x["dex_mod"], side_prio.get(x["side"], 0)), reverse=True)

    opening_markdown = render_opening_statblocks(rolled_units)
    secret = {
        "active": True,
        "encounter_id": encounter_id,
        "round": 1,
        "turn_index": 0,
        "current_unit_id": rolled_units[0]["id"] if rolled_units else "",
        "grid": grid or {"width": 12, "height": 12, "cells": [], "fog_zones": []},
        "units": rolled_units,
        "log": [f"=== 遇敵開戰（{encounter_id}）第 1 輪 ==="] + init_lines,
    }
    write_json(SECRET_COMBAT_PATH, secret)
    write_json(DEATH_SAVES_PATH, {"units": {}})
    pub = _sync_public_combat(secret)
    _append_combat_log(f"開戰【{encounter_id}】先攻順序：" + " → ".join(u["name"] for u in pub["units"]))
    return {
        "combat": pub,
        "initiative_order": [{"id": u["id"], "name": u["name"], "initiative": u["initiative"]} for u in pub["units"]],
        "opening_statblock_markdown": opening_markdown,
        "audit_warnings": audit_warnings,
    }


def _find_unit(secret: dict[str, Any], uid: str) -> dict[str, Any]:
    for u in secret.get("units", []):
        if u["id"] == uid or u["name"] == uid:
            return u
    raise KeyError(f"Unit not found in active combat: {uid}")


def reveal_unit(unit_id: str) -> dict[str, Any]:
    """Reveal a hidden ambusher/reinforcement (True Fog of War) and immediately print its full open stat block."""
    secret = read_json(SECRET_COMBAT_PATH)
    if not secret or not secret.get("active"):
        raise RuntimeError("目前不在戰鬥中。")
    u = _find_unit(secret, unit_id)
    u["hidden"] = False
    card = format_unit_open_statblock(u)
    msg = f"伏兵現身：{u['name']}（先攻 {u['initiative']}）加入公開戰場！"
    secret["log"].append(msg)
    write_json(SECRET_COMBAT_PATH, secret)
    pub = _sync_public_combat(secret)
    _append_combat_log(msg)
    return {"ok": True, "unit_id": u["id"], "statblock_markdown": card, "combat": pub}


def spend_resource(unit_id: str, resource_type: str, key: str = "", amount: int = 1) -> dict[str, Any]:
    """Hard-track expenditure of enemy/unit Legendary Resistance, Legendary Actions, Spell Slots, or Item Charges."""
    secret = read_json(SECRET_COMBAT_PATH)
    if not secret or not secret.get("active"):
        raise RuntimeError("目前不在戰鬥中。")
    u = _find_unit(secret, unit_id)
    amt = max(1, int(amount))

    if resource_type == "legendary_resistance":
        lr = u.get("legendary_resistances")
        if not lr or lr["current"] < amt:
            return {"ok": False, "message": f"{u['name']} 傳奇抗性不足（剩餘 {lr['current'] if lr else 0}）！"}
        lr["current"] -= amt
        msg = f"{u['name']} 消耗傳奇抗性 ×{amt}（剩餘 {lr['current']}/{lr['max']}）"
    elif resource_type == "legendary_action":
        la = u.get("legendary_actions")
        if not la or la["current"] < amt:
            return {"ok": False, "message": f"{u['name']} 本輪傳奇動作點數不足（剩餘 {la['current'] if la else 0}）！"}
        la["current"] -= amt
        msg = f"{u['name']} 消耗傳奇動作 {amt} 點（本輪剩餘 {la['current']}/{la['max']}）"
    elif resource_type == "spell_slot":
        sc = u.get("spellcasting") or {}
        slots = sc.get("slots") or {}
        k = str(key)
        if k not in slots or slots[k]["current"] < amt:
            return {"ok": False, "message": f"{u['name']} {k} 環法術位不足！"}
        slots[k]["current"] -= amt
        msg = f"{u['name']} 消耗 {k} 環法術位（剩餘 {slots[k]['current']}/{slots[k]['max']}）"
    elif resource_type == "charge":
        eq = u.get("equipment") or []
        found = next((it for it in eq if key in it.get("name", "") or it.get("id") == key), None)
        if not found or int(found.get("charges_current", 0)) < amt:
            return {"ok": False, "message": f"{u['name']} 裝備【{key}】充能不足！"}
        found["charges_current"] = int(found["charges_current"]) - amt
        msg = f"{u['name']} 消耗【{found['name']}】充能 {amt} 點（剩餘 {found['charges_current']}/{found.get('charges_max')}）"
    else:
        raise ValueError(f"Unsupported resource_type: {resource_type}")

    secret["log"].append(msg)
    write_json(SECRET_COMBAT_PATH, secret)
    _sync_public_combat(secret)
    _append_combat_log(msg)
    return {"ok": True, "message": msg, "early_stop": False}


def _sync_party_from_combat(secret: dict[str, Any]) -> None:
    """Persist PC/ally HP, temp_hp, exhaustion, concentration, conditions & alive status back to state/party.json."""
    party = read_json(PARTY_PATH)
    if not party or not isinstance(party.get("members"), list):
        return
    changed = False
    for u in secret.get("units", []):
        if u.get("side") not in ("pc", "ally"):
            continue
        match = next(
            (m for m in party["members"] if m.get("id") == u.get("id") or m.get("name") == u.get("name")),
            None,
        )
        if not match:
            continue
        match["hp"] = int(u.get("hp", match.get("hp", 0)))
        match["temp_hp"] = int(u.get("temp_hp", 0))
        match["exhaustion"] = int(u.get("exhaustion", match.get("exhaustion", 0)))
        match["concentration"] = u.get("concentration")
        match["conditions"] = list(u.get("conditions", []))
        match["alive"] = bool(u.get("alive", True))
        changed = True
    if changed:
        write_json(PARTY_PATH, party)
        sync_public_party(party)


def _apply_damage_and_lethality(
    tgt: dict[str, Any],
    damage_total: int,
    *,
    is_crit: bool = False,
) -> dict[str, Any]:
    """Apply HP damage with Massive Damage Instant Death, Drop-to-0 Exhaustion, and Downed Double-Tap Death Saves."""
    old_hp = int(tgt["hp"])
    hp_max = int(tgt["hp_max"])
    temp_absorbed = min(int(tgt.get("temp_hp", 0)), damage_total)
    tgt["temp_hp"] = max(0, int(tgt.get("temp_hp", 0)) - temp_absorbed)
    hp_dmg = damage_total - temp_absorbed
    overflow = max(0, hp_dmg - old_hp)
    tgt["hp"] = max(0, old_hp - hp_dmg)

    dropped = False
    instant_death = False
    exhaustion_added = False
    downed_death_save_fails = 0
    wound = compute_wound_tier(tgt["hp"], hp_max)

    if old_hp > 0 and tgt["hp"] <= 0:
        dropped = True
        if tgt["side"] == "enemy":
            tgt["alive"] = False
            wound = "陣亡處決"
        else:
            if overflow >= hp_max:
                instant_death = True
                tgt["alive"] = False
                if "溢傷即死" not in tgt["conditions"]:
                    tgt["conditions"].append("溢傷即死")
                wound = f"溢傷即死（溢出 {overflow} ≥ 上限 {hp_max}）"
                _record_hidden_death_save_event(tgt["id"], dead=True, reason="massive_damage")
            else:
                tgt["exhaustion"] = min(6, int(tgt.get("exhaustion", 0)) + 1)
                exhaustion_added = True
                if tgt["exhaustion"] >= 6:
                    instant_death = True
                    tgt["alive"] = False
                    wound = "力竭致死（6 層）"
                    _record_hidden_death_save_event(tgt["id"], dead=True, reason="exhaustion_6")
                else:
                    if "倒地" not in tgt["conditions"]:
                        tgt["conditions"].append("倒地")
                    if "昏迷" not in tgt["conditions"]:
                        tgt["conditions"].append("昏迷")
                    wound = f"瀕死倒地（疊加力竭 → {tgt['exhaustion']}/6 層）"
    elif old_hp == 0 and hp_dmg > 0 and tgt["side"] != "enemy" and tgt.get("alive", True):
        # 5.5e Coup de Grace / Double-Tap on an already downed (0 HP) creature!
        if hp_dmg >= hp_max:
            instant_death = True
            tgt["alive"] = False
            if "溢傷即死" not in tgt["conditions"]:
                tgt["conditions"].append("溢傷即死")
            wound = f"倒地溢傷即死（單擊 {hp_dmg} ≥ 上限 {hp_max}）"
            _record_hidden_death_save_event(tgt["id"], dead=True, reason="downed_massive_damage")
        else:
            downed_death_save_fails = 2 if is_crit else 1
            ds_state = _record_hidden_death_save_event(
                tgt["id"],
                add_failures=downed_death_save_fails,
                reason="downed_crit_hit" if is_crit else "downed_hit",
            )
            if ds_state["status"] == "dead":
                instant_death = True
                tgt["alive"] = False
                if "已身亡" not in tgt["conditions"]:
                    tgt["conditions"].append("已身亡")
                wound = "倒地補刀致死（生機斷絕）"
            else:
                # Keep exact failure count 100% hidden in dm_secret/death_saves.json!
                wound = "瀕死遭重創補刀（呼吸驟弱、失血急劇惡化）"

    return {
        "old_hp": old_hp,
        "hp_dmg": hp_dmg,
        "overflow": overflow,
        "dropped": dropped,
        "instant_death": instant_death,
        "exhaustion_added": exhaustion_added,
        "exhaustion_after": tgt.get("exhaustion", 0),
        "downed_hit_recorded_hidden": downed_death_save_fails > 0,
        "wound": wound,
    }


def _record_hidden_death_save_event(
    unit_id: str,
    *,
    add_failures: int = 0,
    dead: bool = False,
    reason: str = "",
) -> dict[str, Any]:
    ds = read_json(DEATH_SAVES_PATH, {"units": {}})
    entry = ds["units"].setdefault(unit_id, {"successes": 0, "failures": 0, "history": [], "status": "dying"})
    if dead:
        entry["failures"] = max(3, int(entry.get("failures", 0)))
        entry["status"] = "dead"
    elif add_failures > 0:
        entry["failures"] = int(entry.get("failures", 0)) + add_failures
        if entry["failures"] >= 3:
            entry["status"] = "dead"
    entry["history"].append({"event": reason, "add_failures": add_failures, "status_after": entry["status"]})
    write_json(DEATH_SAVES_PATH, ds)
    return entry


def move_unit(uid: str, to_x: int, to_y: int, to_z: int = 0, teleport: bool = False) -> dict[str, Any]:
    """Move a unit on 3D grid, checking movement budget, OA triggers, and hidden traps (Early Stop!)."""
    secret = read_json(SECRET_COMBAT_PATH)
    if not secret or not secret.get("active"):
        raise RuntimeError("目前不在戰鬥中。")
    u = _find_unit(secret, uid)
    start = (u["x"], u["y"], u["z"])
    dest = (int(to_x), int(to_y), int(to_z))
    dist_ft = distance_5_10_5_ft(start, dest)

    if not teleport:
        if dist_ft > u.get("movement_left_ft", 0):
            return {
                "ok": False,
                "early_stop": True,
                "reason": "insufficient_movement",
                "message": f"{u['name']} 剩餘移動力 {u.get('movement_left_ft', 0)} 呎，不足以移動 {dist_ft} 呎。",
                "movement_left_ft": u.get("movement_left_ft", 0),
            }

    oa_triggers: list[dict[str, Any]] = []
    if not teleport and not u.get("disengaged", False):
        for other in secret["units"]:
            if not other.get("alive", True) or other["side"] == u["side"] or other.get("reaction_used", False):
                continue
            if other["side"] in ("pc", "ally") and u["side"] in ("pc", "ally"):
                continue
            other_pos = (other["x"], other["y"], other["z"])
            reach = int(other.get("reach_ft", 5))
            if distance_5_10_5_ft(start, other_pos) <= reach and distance_5_10_5_ft(dest, other_pos) > reach:
                oa_triggers.append({"unit_id": other["id"], "name": other["name"], "type": "opportunity_attack"})

    trap_triggered = None
    for cell in secret.get("grid", {}).get("cells", []):
        if int(cell.get("x", -1)) == dest[0] and int(cell.get("y", -1)) == dest[1] and cell.get("secret_trap"):
            trap_triggered = {
                "x": dest[0],
                "y": dest[1],
                "trap_name": cell["secret_trap"],
                "dc": cell.get("trap_dc", 14),
                "damage": cell.get("trap_damage", "2d6"),
            }
            cell["hidden_until_detected"] = False
            break

    u["x"], u["y"], u["z"] = dest
    if not teleport:
        u["movement_left_ft"] = max(0, u.get("movement_left_ft", 0) - dist_ft)

    msg = f"{u['name']} {'傳送' if teleport else '移動'} {dist_ft} 呎 → ({dest[0]}, {dest[1]}, Z={dest[2]*5}呎)｜剩餘移動 {u['movement_left_ft']} 呎"
    secret["log"].append(msg)
    write_json(SECRET_COMBAT_PATH, secret)
    _sync_public_combat(secret)
    _append_combat_log(msg)

    early_stop = bool(oa_triggers or trap_triggered)
    return {
        "ok": True,
        "message": msg,
        "distance_ft": dist_ft,
        "movement_left_ft": u["movement_left_ft"],
        "oa_triggers": oa_triggers,
        "trap_triggered": trap_triggered,
        "early_stop": early_stop,
        "early_stop_reason": "trap_triggered" if trap_triggered else ("reaction_prompt" if oa_triggers else None),
    }


def resolve_attack(
    attacker_id: str,
    target_id: str,
    attack_bonus: int,
    damage_expr: str,
    damage_type: str = "slashing",
    *,
    advantage: bool = False,
    disadvantage: bool = False,
    crit_min: int = 20,
    mastery: str | None = None,
    ability_mod_for_graze: int = 0,
    maximize: bool = False,
    vulnerability: bool = False,
    resistance: bool = False,
    immunity: bool = False,
    ranged_check_cover: bool = False,
    rng: random.Random | None = None,
) -> dict[str, Any]:
    """Resolve a 5.5e attack with cover, transparent formula, smart reactions, lethality, & weapon mastery."""
    secret = read_json(SECRET_COMBAT_PATH)
    if not secret or not secret.get("active"):
        raise RuntimeError("目前不在戰鬥中。")
    atk = _find_unit(secret, attacker_id)
    tgt = _find_unit(secret, target_id)

    cover_info = {"cover": "none", "ac_and_dex_save_bonus": 0, "blocked": False, "label_zh": "無遮蔽"}
    if ranged_check_cover:
        cover_info = check_cover(secret.get("grid", {}), (atk["x"], atk["y"], atk["z"]), (tgt["x"], tgt["y"], tgt["z"]))
        if cover_info["blocked"]:
            return {"ok": False, "hit": False, "blocked_by_cover": True, "formula": f"{atk['name']} 攻擊 {tgt['name']}：遭全遮蔽完全阻擋！"}

    eff_ac = int(tgt["ac"]) + int(cover_info["ac_and_dex_save_bonus"])
    roll = roll_d20(attack_bonus, advantage=advantage, disadvantage=disadvantage, rng=rng)
    is_fumble = roll["is_nat1"]
    hit = (roll["natural"] >= crit_min) or ((not is_fumble) and roll["total"] >= eff_ac)
    # 5.5e Unconscious rule: any hit from within 5 ft of an Unconscious target is an automatic critical hit!
    within_5ft = distance_5_10_5_ft((atk["x"], atk["y"], atk["z"]), (tgt["x"], tgt["y"], tgt["z"])) <= 5
    auto_crit_unconscious = hit and within_5ft and ("昏迷" in tgt.get("conditions", []))
    is_crit = (roll["natural"] >= crit_min) or auto_crit_unconscious

    reaction_prompt = None
    if hit and (not is_crit) and tgt.get("has_shield_spell") and (not tgt.get("reaction_used", False)):
        if roll["total"] < eff_ac + 5:
            reaction_prompt = {
                "unit_id": tgt["id"],
                "name": tgt["name"],
                "reaction": "shield",
                "message": f"【智慧反應詢問】{tgt['name']} 命中值 {roll['total']} < {eff_ac}+5，施放《護盾術》可成功擋下此擊！是否消耗反應與 1 環法術位？",
            }

    atk_line = f"[攻擊結算：{atk['name']} → {tgt['name']}｜{roll['formula']} vs AC {eff_ac}（{cover_info['label_zh']}）➔ {'重擊命中！' if is_crit else ('命中' if hit else '未命中')}]"

    damage_total = 0
    dmg_line = ""
    conc_check = None
    mastery_note = None
    lethality: dict[str, Any] = {"dropped": False, "instant_death": False, "exhaustion_added": False}

    if hit:
        dmg_res = roll_expr(damage_expr, crit=is_crit, maximize=maximize, rng=rng)
        raw_dmg = max(0, dmg_res["total"])
        if immunity:
            damage_total = 0
            mod_note = "（免疫 → 0）"
        else:
            val = raw_dmg
            mod_note = ""
            if resistance:
                val = val // 2
                mod_note += "（抗性減半）"
            if vulnerability:
                val = val * 2
                mod_note += "（易傷翻倍）"
            damage_total = val

        lethality = _apply_damage_and_lethality(tgt, damage_total, is_crit=is_crit)
        dmg_line = f"[傷害結算：{dmg_res['formula']} {damage_type}{mod_note}｜{tgt['name']} HP {lethality['old_hp']} - {lethality['hp_dmg']} = {tgt['hp']}/{tgt['hp_max']}（{lethality['wound']}）]"

        if tgt.get("concentration") and damage_total > 0:
            if tgt["hp"] <= 0:
                conc_check = {"broken": True, "spell": tgt["concentration"], "formula": f"{tgt['name']} 倒地，專注《{tgt['concentration']}》自動中斷！"}
                tgt["concentration"] = None
            else:
                dc = min(30, max(10, damage_total // 2))
                c_roll = roll_d20(int(tgt.get("con_save_mod", 0)), rng=rng)
                broken = c_roll["total"] < dc
                conc_check = {
                    "dc": dc,
                    "roll": c_roll,
                    "broken": broken,
                    "spell": tgt["concentration"],
                    "formula": f"[專注豁免：{tgt['name']} {c_roll['formula']} vs DC {dc} ➔ {'維持成功' if not broken else '專注中斷！'}]",
                }
                if broken:
                    tgt["concentration"] = None

        if mastery and mastery.lower() in WEAPON_MASTERIES_2024:
            mastery_note = f"武器精通【{mastery.upper()}】：{WEAPON_MASTERIES_2024[mastery.lower()]}"
    elif mastery and mastery.lower() == "graze" and ability_mod_for_graze > 0 and not immunity:
        graze_dmg = ability_mod_for_graze // 2 if resistance else ability_mod_for_graze
        damage_total = graze_dmg
        lethality = _apply_damage_and_lethality(tgt, graze_dmg)
        dmg_line = f"[武器精通・擦傷 (Graze)：失手仍造成 {graze_dmg} {damage_type}｜{tgt['name']} HP {lethality['old_hp']} → {tgt['hp']}/{tgt['hp_max']}（{lethality['wound']}）]"

    secret["log"].append(atk_line)
    if dmg_line:
        secret["log"].append(dmg_line)
    if conc_check:
        secret["log"].append(conc_check["formula"])
    write_json(SECRET_COMBAT_PATH, secret)
    _sync_public_combat(secret)
    _sync_party_from_combat(secret)
    _append_combat_log(atk_line + (f" ｜ {dmg_line}" if dmg_line else ""))

    target_dropped = bool(lethality.get("dropped"))
    early_stop = bool(reaction_prompt or target_dropped)
    return {
        "ok": True,
        "hit": hit,
        "crit": is_crit,
        "attack_line": atk_line,
        "damage_line": dmg_line,
        "damage_total": damage_total,
        "target_hp": tgt["hp"],
        "target_dropped": target_dropped,
        "instant_death": bool(lethality.get("instant_death")),
        "exhaustion_added": bool(lethality.get("exhaustion_added")),
        "target_exhaustion": tgt.get("exhaustion", 0),
        "concentration_check": conc_check,
        "mastery_note": mastery_note,
        "reaction_prompt": reaction_prompt,
        "early_stop": early_stop,
        "early_stop_reason": "reaction_prompt" if reaction_prompt else ("target_dropped" if target_dropped else None),
    }


def resolve_aoe(
    caster_name: str,
    spell_name: str,
    damage_expr: str,
    damage_type: str,
    save_ability: str,
    save_dc: int,
    targets: list[dict[str, Any]],
    *,
    save_half: bool = True,
    rng: random.Random | None = None,
) -> dict[str, Any]:
    """5.5e AoE: ONE single shared damage roll; per-target saves with NO nat-20 auto-success; full lethality."""
    secret = read_json(SECRET_COMBAT_PATH)
    if not secret or not secret.get("active"):
        raise RuntimeError("目前不在戰鬥中。")
    dmg_res = roll_expr(damage_expr, rng=rng)
    base_dmg = max(0, dmg_res["total"])
    results: list[dict[str, Any]] = []
    lines = [f"[範圍法術：{caster_name}《{spell_name}》單次傷害擲骰 {dmg_res['formula']} {damage_type}｜{save_ability} 豁免 DC {save_dc}]"]

    for t_spec in targets:
        tgt = _find_unit(secret, t_spec["id"])
        s_mod = int(t_spec.get("save_mod", 0))
        s_roll = roll_d20(s_mod, advantage=bool(t_spec.get("advantage", False)), disadvantage=bool(t_spec.get("disadvantage", False)), rng=rng)
        saved = s_roll["total"] >= save_dc
        dmg = (base_dmg // 2 if save_half else 0) if saved else base_dmg
        if t_spec.get("immunity"):
            dmg = 0
        elif t_spec.get("resistance"):
            dmg //= 2
        elif t_spec.get("vulnerability"):
            dmg *= 2

        lethality = _apply_damage_and_lethality(tgt, dmg)
        line = f"  • {tgt['name']} [豁免結算：{s_roll['formula']} vs DC {save_dc} ➔ {'成功' if saved else '失敗'}]｜HP {lethality['old_hp']} - {lethality['hp_dmg']} = {tgt['hp']}/{tgt['hp_max']}（{lethality['wound']}）"
        lines.append(line)
        results.append({
            "id": tgt["id"],
            "name": tgt["name"],
            "saved": saved,
            "damage": dmg,
            "hp_after": tgt["hp"],
            "instant_death": lethality["instant_death"],
            "exhaustion_added": lethality["exhaustion_added"],
            "line": line,
        })

    secret["log"].extend(lines)
    write_json(SECRET_COMBAT_PATH, secret)
    _sync_public_combat(secret)
    _sync_party_from_combat(secret)
    _append_combat_log("\n".join(lines))
    return {"base_damage": base_dmg, "damage_formula": dmg_res["formula"], "results": results, "lines": lines}


def resolve_death_save(unit_id: str, rng: random.Random | None = None) -> dict[str, Any]:
    """100% hidden Death Save logged strictly to state/dm_secret/; returns only qualitative vital cues."""
    ds = read_json(DEATH_SAVES_PATH, {"units": {}})
    secret = read_json(SECRET_COMBAT_PATH, {"active": False, "units": []})
    entry = ds["units"].setdefault(unit_id, {"successes": 0, "failures": 0, "history": [], "status": "dying"})
    roll = roll_d20(0, rng=rng)
    nat = roll["natural"]

    if nat == 20:
        entry["successes"] = 3
        entry["status"] = "revived_1hp"
        cue = "胸膛猛然劇烈起伏，吐出一口濁氣，竟憑藉頑強求生意志勉強恢復了意識（恢復 1 點生命值）！"
        if secret.get("active"):
            try:
                u = _find_unit(secret, unit_id)
                u["hp"] = 1
                u["conditions"] = [c for c in u.get("conditions", []) if c != "昏迷"]
                write_json(SECRET_COMBAT_PATH, secret)
                _sync_public_combat(secret)
                _sync_party_from_combat(secret)
            except KeyError:
                pass
    elif nat == 1:
        entry["failures"] += 2
        cue = "抽搐了一下，口鼻滲出大量鮮血，呼吸驟然變得極為微弱危險。"
    elif nat >= 10:
        entry["successes"] += 1
        cue = "胸口微弱但仍維持著規律的起伏，出血似乎暫時緩了下來。"
    else:
        entry["failures"] += 1
        cue = "臉色愈發慘白冰冷，脈搏斷續不定，生命氣息正在快速流失。"

    if entry["failures"] >= 3 and entry["status"] != "revived_1hp":
        entry["status"] = "dead"
        cue = "最後一絲氣息散盡，瞳孔失去焦距——已徹底身亡。"
    elif entry["successes"] >= 3 and entry["status"] == "dying":
        entry["status"] = "stable"
        cue = "呼吸終於漸趨平穩，傷口不再急遽失血（已穩定傷勢，仍昏迷）。"

    entry["history"].append({"natural": nat, "status_after": entry["status"]})
    write_json(DEATH_SAVES_PATH, ds)

    return {
        "unit_id": unit_id,
        "public_vital_cue": cue,
        "outcome_state": entry["status"],
        "hidden_log_path": "state/dm_secret/death_saves.json",
    }


def end_turn(explicit_player_confirmed: bool = True) -> dict[str, Any]:
    """Advance initiative order ONLY when explicitly confirmed; auto-recharge Legendary Actions on owner's turn."""
    if not explicit_player_confirmed:
        return {"ok": False, "message": "違反主角回合主權鐵律：未經玩家親口宣告「結束回合」不可切換順位。"}
    secret = read_json(SECRET_COMBAT_PATH)
    if not secret or not secret.get("active"):
        raise RuntimeError("目前不在戰鬥中。")
    units = secret["units"]
    n = len(units)
    if n == 0:
        return {"ok": False, "message": "無戰鬥單位。"}

    idx = secret["turn_index"]
    for _ in range(n):
        idx += 1
        if idx >= n:
            idx = 0
            secret["round"] += 1
            secret["log"].append(f"=== 進入第 {secret['round']} 輪 ===")
        if units[idx].get("alive", True):
            break

    nxt = units[idx]
    nxt["movement_left_ft"] = nxt.get("speed_ft", 30)
    nxt["action_used"] = False
    nxt["bonus_action_used"] = False
    nxt["reaction_used"] = False
    nxt["spell_slot_spent_this_turn"] = False
    nxt["disengaged"] = False

    # Auto-recharge Legendary Actions at the start of the legendary creature's turn!
    la_note = ""
    if nxt.get("legendary_actions"):
        nxt["legendary_actions"]["current"] = nxt["legendary_actions"]["max"]
        la_note = f"｜傳奇動作回滿 ({nxt['legendary_actions']['max']}/{nxt['legendary_actions']['max']})"

    secret["turn_index"] = idx
    secret["current_unit_id"] = nxt["id"]
    msg = f"輪到 {nxt['name']} 行動（第 {secret['round']} 輪｜移動力 {nxt['movement_left_ft']} 呎{la_note}）"
    secret["log"].append(msg)
    write_json(SECRET_COMBAT_PATH, secret)
    pub = _sync_public_combat(secret)
    return {"ok": True, "round": secret["round"], "current_unit": nxt["id"], "message": msg, "combat": pub}


def end_combat() -> dict[str, Any]:
    secret = read_json(SECRET_COMBAT_PATH, {"active": False})
    secret["active"] = False
    write_json(SECRET_COMBAT_PATH, secret)
    _sync_party_from_combat(secret)
    pub = _sync_public_combat(secret)
    _append_combat_log("=== 戰鬥結束 ===")
    return {"ok": True, "combat": pub}


def execute_batch(actions: list[dict[str, Any]], rng: random.Random | None = None) -> dict[str, Any]:
    """Execute compound turn actions (move/attack/aoe/spend) in 1 tool call with Conditional Early Stop!"""
    executed: list[dict[str, Any]] = []
    remaining: list[dict[str, Any]] = []
    stopped_early = False
    stop_reason = None

    for idx, act in enumerate(actions):
        kind = act.get("type")
        if kind == "move":
            res = move_unit(act["unit_id"], act["x"], act["y"], act.get("z", 0), teleport=bool(act.get("teleport", False)))
        elif kind == "attack":
            res = resolve_attack(
                act["attacker_id"],
                act["target_id"],
                int(act["attack_bonus"]),
                act["damage_expr"],
                act.get("damage_type", "slashing"),
                advantage=bool(act.get("advantage", False)),
                disadvantage=bool(act.get("disadvantage", False)),
                crit_min=int(act.get("crit_min", 20)),
                mastery=act.get("mastery"),
                ability_mod_for_graze=int(act.get("ability_mod_for_graze", 0)),
                maximize=bool(act.get("maximize", False)),
                vulnerability=bool(act.get("vulnerability", False)),
                resistance=bool(act.get("resistance", False)),
                immunity=bool(act.get("immunity", False)),
                ranged_check_cover=bool(act.get("ranged_check_cover", False)),
                rng=rng,
            )
        elif kind == "aoe":
            res = resolve_aoe(
                act["caster_name"],
                act["spell_name"],
                act["damage_expr"],
                act.get("damage_type", "fire"),
                act.get("save_ability", "DEX"),
                int(act["save_dc"]),
                act["targets"],
                save_half=bool(act.get("save_half", True)),
                rng=rng,
            )
            res["early_stop"] = False
        elif kind == "spend":
            res = spend_resource(
                act["unit_id"],
                act["resource_type"],
                act.get("key", ""),
                int(act.get("amount", 1)),
            )
        else:
            raise ValueError(f"Unsupported batch action type: {kind}")

        executed.append({"action": act, "result": res})
        if res.get("early_stop"):
            stopped_early = True
            stop_reason = res.get("early_stop_reason") or res.get("reason")
            remaining = actions[idx + 1 :]
            break

    secret = read_json(SECRET_COMBAT_PATH, {})
    cur_id = secret.get("current_unit_id")
    cur_state = None
    if cur_id:
        try:
            cu = _find_unit(secret, cur_id)
            cur_state = {
                "unit_id": cu["id"],
                "name": cu["name"],
                "movement_left_ft": cu.get("movement_left_ft", 0),
                "action_used": cu.get("action_used", False),
                "bonus_action_used": cu.get("bonus_action_used", False),
            }
        except KeyError:
            pass

    return {
        "executed_count": len(executed),
        "stopped_early": stopped_early,
        "stop_reason": stop_reason,
        "executed": executed,
        "unexecuted_queue": remaining,
        "active_unit_resources": cur_state,
    }


def render_ascii_grid() -> str:
    """Pure half-width 2-char monospace ASCII tactical grid fallback."""
    pub = read_json(PUBLIC_COMBAT_PATH)
    if not pub or not pub.get("active"):
        return "目前沒有進行中的戰鬥棋盤。"
    grid = pub.get("grid", {"width": 12, "height": 12, "cells": []})
    w = int(grid.get("width", 12))
    h = int(grid.get("height", 12))
    board = [[".." for _ in range(w)] for _ in range(h)]

    for cell in grid.get("cells", []):
        cx, cy = int(cell.get("x", -1)), int(cell.get("y", -1))
        if 0 <= cx < w and 0 <= cy < h:
            cov = cell.get("cover", "none")
            if cov == "full":
                board[cy][cx] = "##"
            elif cov == "three_quarters":
                board[cy][cx] = "++"
            elif cov == "half":
                board[cy][cx] = "=="
            elif cell.get("difficult"):
                board[cy][cx] = "~~"

    legend: list[str] = []
    for u in pub.get("units", []):
        if not u.get("alive", True):
            continue
        ux, uy = int(u["x"]), int(u["y"])
        code = (u.get("code") or "U?")[:2].ljust(2, ".")
        if 0 <= ux < w and 0 <= uy < h:
            board[uy][ux] = code
        z_str = f" Z=+{u['z']*5}ft" if u.get("z", 0) > 0 else ""
        legend.append(f"{code}={u['name']}({u['hp']}/{u['hp_max']} {u['wound_tier']}{z_str})")

    header = "   " + " ".join(f"{x:02d}" for x in range(w))
    rows = [header]
    for y in range(h):
        rows.append(f"{y:02d} " + " ".join(board[y]))
    rows.append("圖例: ..空地 ==半遮蔽 ++3/4遮蔽 ##全遮蔽 ~~困難地形")
    rows.append("單位: " + " | ".join(legend))
    return "\n".join(rows)
