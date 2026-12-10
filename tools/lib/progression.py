"""4.1 & 3.2 Progression, Hardcore Rests, Anti-Double-Dip XP, and 21+ 20-Slot Hit Die Swap."""

from __future__ import annotations

import math
from typing import Any

from .dice import ability_mod
from .paths import STATE_DIR, read_json, write_json
from .query import sync_public_party
from .world_time import advance_time

WORLD_PATH = STATE_DIR / "world.json"
PARTY_PATH = STATE_DIR / "party.json"

XP_THRESHOLDS_5_5E = {
    1: 0, 2: 300, 3: 900, 4: 2700, 5: 6500, 6: 14000, 7: 23000, 8: 34000, 9: 48000, 10: 64000,
    11: 85000, 12: 100000, 13: 120000, 14: 140000, 15: 165000, 16: 195000, 17: 225000,
    18: 265000, 19: 305000, 20: 355000,
}

DIE_AVG = {6: 4, 8: 5, 10: 6, 12: 7}


def _die_sides(die_str: str) -> int:
    return int(str(die_str).lower().lstrip("d"))


def _find_member(party: dict[str, Any], member_id: str) -> dict[str, Any]:
    for m in party.get("members", []):
        if m.get("id") == member_id or m.get("name") == member_id:
            return m
    raise KeyError(f"找不到角色：{member_id}")


def award_xp(encounter_id: str, total_xp: int, highest_cr: float = 1.0) -> dict[str, Any]:
    """5.5e split XP with encounter_id anti-double-dip and Lv20+ CR<13 = 0 XP rule."""
    world = read_json(WORLD_PATH)
    party = read_json(PARTY_PATH)
    resolved = world.setdefault("resolved_encounters", [])
    if encounter_id in resolved:
        return {"ok": False, "already_awarded": True, "message": f"遭遇 {encounter_id} 已結算過 XP，禁止重複刷取！"}

    present = [m for m in party.get("members", []) if m.get("present", True)]
    if not present:
        return {"ok": False, "message": "沒有在場隊員可分配 XP。"}

    per_member = int(total_xp) // len(present)
    breakdown: list[dict[str, Any]] = []
    for m in present:
        lv = int(m.get("total_level", 1))
        gained = 0 if (lv >= 20 and highest_cr < 13) else per_member
        m["xp"] = int(m.get("xp", 0)) + gained

        ready = False
        if lv < 20:
            next_req = XP_THRESHOLDS_5_5E.get(lv + 1, 999999999)
            ready = m["xp"] >= next_req
        else:
            # Every 50,000 XP past 355,000 grants a Lv 21+ milestone.
            milestones_earned = max(0, (m["xp"] - 355000) // 50000)
            milestones_used = max(0, lv - 20)
            ready = milestones_earned > milestones_used
        if ready:
            m["pending_level_up"] = True

        breakdown.append({
            "id": m["id"],
            "name": m["name"],
            "gained_xp": gained,
            "total_xp": m["xp"],
            "pending_level_up": bool(m.get("pending_level_up", False)),
            "note": "20 級以上面對 CR < 13 目標不獲 XP" if (lv >= 20 and highest_cr < 13) else "",
        })

    resolved.append(encounter_id)
    write_json(WORLD_PATH, world)
    write_json(PARTY_PATH, party)
    sync_public_party(party, world)
    return {"ok": True, "encounter_id": encounter_id, "per_member_base": per_member, "breakdown": breakdown}


def apply_level_up(
    member_id: str,
    class_name: str,
    hit_die: int,
    *,
    mode: str = "standard",
    boon_name: str = "",
    primary_ability_score: int = 13,
    has_tough_feat: bool = False,
    bypass_long_rest_check: bool = False,
) -> dict[str, Any]:
    """Level up 1-20 (fixed avg HP) or 21+ (Epic Boon or 20-slot Hit Die Swap)."""
    party = read_json(PARTY_PATH)
    m = _find_member(party, member_id)

    if not bypass_long_rest_check and not m.get("long_rest_completed_for_levelup", False):
        return {
            "ok": False,
            "message": f"{m['name']} 尚未完成一次完整長休，依 4.1 規則須待長休結束後方可正式升級！",
        }

    hd_sides = int(hit_die)
    if hd_sides not in DIE_AVG:
        raise ValueError(f"Unsupported hit die d{hd_sides}. Must be one of 6, 8, 10, 12.")

    cur_total = int(m.get("total_level", 1))
    con_mod = ability_mod(m.get("abilities", {}).get("CON", 10))
    tough_add = 2 if has_tough_feat else 0
    hd_pool = m.setdefault("hit_dice_20", {"origin_max_die": f"d{hd_sides}", "growth_dice": [], "available_count": cur_total})

    hp_gain = 0
    swap_detail = ""

    if cur_total < 20:
        new_avg = DIE_AVG[hd_sides]
        hp_gain = max(1, new_avg + con_mod + tough_add)
        m["hp_max"] = int(m.get("hp_max", 0)) + hp_gain
        m["hp"] = int(m.get("hp", 0)) + hp_gain
        m["total_level"] = cur_total + 1
        hd_pool.setdefault("growth_dice", []).append(f"d{hd_sides}")
        hd_pool["available_count"] = min(20, int(hd_pool.get("available_count", 0)) + 1)
        _increment_class(m, class_name, hd_sides)
        swap_detail = f"標準升級（固定平骰 d{hd_sides}={new_avg} + CON({con_mod:+d}){' + Tough(+2)' if tough_add else ''} = +{hp_gain} HP）"
    else:
        # Lv 21+ legendary progression
        if mode == "epic_boon":
            m["total_level"] = cur_total + 1
            m.setdefault("epic_boons", []).append(boon_name or "傳奇恩惠（未命名）")
            swap_detail = f"21+ 級選擇傳奇恩惠：【{boon_name or '傳奇恩惠'}】（熟練加值鎖 +6，法術位與生命骰槽鎖 20 級）"
        else:
            if primary_ability_score < 13:
                return {"ok": False, "message": f"21+ 級兼職【{class_name}】失敗：主屬性 {primary_ability_score} 未達 13 門檻。"}
            new_cls_lv = _increment_class(m, class_name, hd_sides)
            m["total_level"] = cur_total + 1
            growth = hd_pool.setdefault("growth_dice", [])
            # Ensure growth pool has 19 slots if character was imported directly at Lv 20.
            while len(growth) < 19:
                growth.append(hd_pool.get("origin_max_die", "d8"))

            if new_cls_lv < 20:
                # Compare new class avg die against smallest slot in the 19 growth slots!
                new_avg = DIE_AVG[hd_sides]
                smallest_idx = min(range(len(growth)), key=lambda i: _die_sides(growth[i]))
                old_sides = _die_sides(growth[smallest_idx])
                old_avg = DIE_AVG[old_sides]
                if new_avg > old_avg:
                    growth[smallest_idx] = f"d{hd_sides}"
                    hp_gain = new_avg - old_avg
                    m["hp_max"] = int(m.get("hp_max", 0)) + hp_gain
                    m["hp"] = int(m.get("hp", 0)) + hp_gain
                    swap_detail = f"20 槽 Hit Die Swap（成長槽）：以 {class_name} Lv.{new_cls_lv} 平骰 d{hd_sides}({new_avg}) 替換最小槽 d{old_sides}({old_avg}) → 補差額 +{hp_gain} HP"
                else:
                    swap_detail = f"20 槽 Hit Die Swap（成長槽）：新平骰 d{hd_sides}({new_avg}) 未大於現有最小槽 d{old_sides}({old_avg}) → 棄用 (+0 HP)"
            else:
                # Reached Lv 20 in the new multiclass -> compare full max die against origin_max_die!
                old_origin = _die_sides(hd_pool.get("origin_max_die", "d6"))
                if hd_sides > old_origin:
                    hd_pool["origin_max_die"] = f"d{hd_sides}"
                    hp_gain = hd_sides - old_origin
                    m["hp_max"] = int(m.get("hp_max", 0)) + hp_gain
                    m["hp"] = int(m.get("hp", 0)) + hp_gain
                    swap_detail = f"20 槽 Hit Die Swap（出身滿骰槽）：{class_name} 練滿 Lv.20，以滿骰 d{hd_sides}({hd_sides}) 替換原出身槽 d{old_origin}({old_origin}) → 補差額 +{hp_gain} HP"
                else:
                    swap_detail = f"20 槽 Hit Die Swap（出身滿骰槽）：新滿骰 d{hd_sides}({hd_sides}) 未大於原出身槽 d{old_origin}({old_origin}) → 棄用 (+0 HP)"

    m["pending_level_up"] = False
    m["long_rest_completed_for_levelup"] = False
    write_json(PARTY_PATH, party)
    sync_public_party(party)
    return {
        "ok": True,
        "member": m["name"],
        "new_total_level": m["total_level"],
        "hp_gain": hp_gain,
        "hp_max": m["hp_max"],
        "detail": swap_detail,
        "hit_dice_20": m["hit_dice_20"],
    }


def _increment_class(member: dict[str, Any], class_name: str, hit_die: int) -> int:
    classes = member.setdefault("classes", [])
    for c in classes:
        if c["name"] == class_name:
            c["level"] = int(c["level"]) + 1
            return c["level"]
    classes.append({"name": class_name, "subclass": "", "level": 1, "hit_die": hit_die})
    return 1


def run_short_rest(minutes: int = 60) -> dict[str, Any]:
    """Short rest: advance 60 minutes & refresh short-rest resources."""
    world = read_json(WORLD_PATH)
    party = read_json(PARTY_PATH)
    time_res = advance_time(world, minutes=minutes)
    refreshed: list[str] = []
    for m in party.get("members", []):
        if not m.get("present", True):
            continue
        for rname, rval in m.get("resources", {}).items():
            if rval.get("reset") in ("short", "short_or_long"):
                rval["current"] = rval.get("max", rval.get("current", 0))
                refreshed.append(f"{m['name']}:{rname}")
    write_json(WORLD_PATH, world)
    write_json(PARTY_PATH, party)
    sync_public_party(party, world)
    return {"ok": True, "time": time_res, "refreshed_resources": refreshed}


def run_long_rest(
    *,
    explicit_player_declared: bool = True,
    slept_in_medium_or_heavy_armor: bool = False,
    force_bypass_cooldown: bool = False,
) -> dict[str, Any]:
    """Hardcore 5.5e Long Rest: explicit player declaration, 24h cooldown, rations, armor penalty, 2024 full Hit Dice."""
    if not explicit_player_declared:
        return {"ok": False, "message": "違反主動長休鐵律：必須由玩家明確輸入「長休」或「睡覺」方可執行。"}

    world = read_json(WORLD_PATH)
    party = read_json(PARTY_PATH)
    now_min = int(world["time"].get("total_elapsed_minutes", 0))
    last_lr = world["time"].get("last_long_rest_minute")
    if (not force_bypass_cooldown) and (last_lr is not None) and (now_min - int(last_lr) < 1440):
        rem = 1440 - (now_min - int(last_lr))
        return {
            "ok": False,
            "message": f"距離上次長休未滿 24 小時（尚需約 {rem // 60} 小時 {rem % 60} 分鐘），不可重複受益於長休。",
        }

    # Advance 8 hours (480 minutes)
    time_res = advance_time(world, minutes=480)
    world["time"]["last_long_rest_minute"] = world["time"]["total_elapsed_minutes"]

    reports: list[dict[str, Any]] = []
    for m in party.get("members", []):
        if not m.get("present", True):
            continue
        # Consume 1 ration
        fed = False
        for it in m.get("inventory", []):
            if "口糧" in it.get("name", "") and int(it.get("qty", 0)) > 0:
                it["qty"] = int(it["qty"]) - 1
                fed = True
                break

        m["hp"] = int(m.get("hp_max", 1))
        m["temp_hp"] = 0
        m["concentration"] = None
        for lv, sl in m.get("spell_slots", {}).items():
            sl["current"] = sl.get("max", sl.get("current", 0))
        for rval in m.get("resources", {}).values():
            if rval.get("reset") in ("short", "short_or_long", "long", "dawn"):
                rval["current"] = rval.get("max", rval.get("current", 0))

        hd = m.setdefault("hit_dice_20", {"origin_max_die": "d8", "growth_dice": [], "available_count": 1})
        max_hd = min(20, int(m.get("total_level", 1)))
        armor_pen = slept_in_medium_or_heavy_armor and bool(m.get("wearing_heavy_or_medium_armor", False))
        if armor_pen:
            rec_hd = max(1, max_hd // 4)
            hd["available_count"] = min(max_hd, int(hd.get("available_count", 0)) + rec_hd)
            exh_note = "硬穿中／重甲入睡：僅恢復 1/4 生命骰且不消除力竭！"
        else:
            hd["available_count"] = max_hd  # 2024 5.5e: Full Hit Dice recovery!
            if m.get("wearing_heavy_or_medium_armor"):
                m["armor_donned"] = False
            if fed and int(m.get("exhaustion", 0)) > 0:
                m["exhaustion"] = int(m["exhaustion"]) - 1
            exh_note = "2024 完整長休：生命值與全部生命骰回滿" + ("、消除 1 層力竭" if fed else "（缺口糧未消力竭）")

        m["long_rest_completed_for_levelup"] = True
        reports.append({
            "name": m["name"],
            "fed": fed,
            "armor_penalty": armor_pen,
            "hp": f"{m['hp']}/{m['hp_max']}",
            "hit_dice_available": f"{hd['available_count']}/{max_hd}",
            "exhaustion": m.get("exhaustion", 0),
            "pending_level_up_unlocked": bool(m.get("pending_level_up", False)),
            "note": exh_note,
        })

    write_json(WORLD_PATH, world)
    write_json(PARTY_PATH, party)
    sync_public_party(party, world)
    return {"ok": True, "time": time_res, "reports": reports}
