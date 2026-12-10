"""4.2 Magic Item 100-Point Nonlinear Scorer, Overclock, Flaws/Curses, Scrolls, and 6-Dim Custom Spell Budgeter."""

from __future__ import annotations

import math
from typing import Any

from .paths import load_table


def score_charge_pool(
    max_level: int,
    daily_avg_recharge: float,
    max_charges: int,
    *,
    no_shatter_risk: bool = True,
    extra_spells: int = 0,
    cantrips: int = 0,
    free_low_spells: int = 0,
    elite_utility: float = 0.0,
) -> float:
    tbl = load_table("item_crafting.json")["charge_pool_level_base"]
    p_lmax = float(tbl[str(max_level)])
    breadth = extra_spells * 0.4 + cantrips * 0.4 + free_low_spells * 0.8 + min(2.0, max(0.0, float(elite_utility)))
    val = p_lmax + 0.35 * float(daily_avg_recharge) + 1.0 * math.sqrt(max(0, int(max_charges))) + (2.0 if no_shatter_risk else 0.0) + breadth
    return round(val, 2)


def score_five_factor(
    spell_equiv_level: int,
    *,
    base_b: float | None = None,
    action_economy: str = "action",
    frequency: str = "daily_1",
    no_concentration: str = "normal",
    condition_discount: str = "general",
    synergy_tax_rate: float = 0.0,
) -> float:
    ff = load_table("item_crafting.json")["five_factor"]
    b = float(base_b) if base_b is not None else float(ff["base_b_mid"][str(spell_equiv_level)])
    val = (
        b
        * float(ff["action_economy"][action_economy])
        * float(ff["frequency"][frequency])
        * float(ff["no_concentration"][no_concentration])
        * float(ff["condition_discount"][condition_discount])
        * (1.0 + float(synergy_tax_rate))
    )
    return round(val, 2)


def _rarity_by_rank(rarities: list[dict[str, Any]], rank: int) -> dict[str, Any]:
    for r in rarities:
        if r["rank"] == rank:
            return r
    return rarities[-1]


def _rarity_rank_by_id(rarities: list[dict[str, Any]], rid: str) -> int:
    for r in rarities:
        if r["id"] == rid:
            return int(r["rank"])
    return 1


def evaluate_magic_item(spec: dict[str, Any]) -> dict[str, Any]:
    """Full 4.2 Magic Item evaluator: nonlinear anchors, compression tax, open floor escalation, overclock & flaws."""
    cfg = load_table("item_crafting.json")
    rarities = cfg["rarities"]
    anchors = cfg["nonlinear_anchors"]
    tax_cfg = cfg["compression_tax"]
    flaw_cfg = cfg["flaws_and_curses"]
    flaw_by_id = {f["id"]: f for f in flaw_cfg["catalog"]}

    features_out: list[dict[str, Any]] = []
    floor_rank = 1
    item_affinity_tags: set[str] = set(spec.get("affinity_tags", []))

    for f in spec.get("features", []):
        ftype = f.get("type", "custom_points")
        f_tags = set(f.get("affinity_tags", []))
        item_affinity_tags.update(f_tags)
        f_floor = _rarity_rank_by_id(rarities, f.get("floor_rarity", "common"))

        if ftype == "anchor":
            cat = f["category"]
            val_key = str(f["value"])
            if cat == "passives":
                pts = float(anchors["passives"][val_key])
                if val_key == "hover_fly_40ft_no_conc":
                    f_floor = max(f_floor, 5)
                elif val_key in ("magic_resistance", "elemental_resistance_common", "elemental_resistance_rare"):
                    f_floor = max(f_floor, 3)
            else:
                pts = float(anchors[cat][val_key])
                iv = int(val_key)
                if iv >= 4:
                    f_floor = max(f_floor, 6)  # +4/+5 escalates straight to Artifact (125+)
                elif cat == "armor_or_shield_unattuned":
                    f_floor = max(f_floor, {1: 3, 2: 4, 3: 5}.get(iv, 6))
                elif cat in ("spell_attack_attuned", "spell_save_dc_attuned", "deflection_ac_attuned", "weapon_unattuned"):
                    f_floor = max(f_floor, {1: 2, 2: 3, 3: 4}.get(iv, 6))
        elif ftype == "charge_pool":
            pts = score_charge_pool(
                int(f["max_level"]),
                float(f.get("daily_avg_recharge", 0)),
                int(f.get("max_charges", 0)),
                no_shatter_risk=bool(f.get("no_shatter_risk", True)),
                extra_spells=int(f.get("extra_spells", 0)),
                cantrips=int(f.get("cantrips", 0)),
                free_low_spells=int(f.get("free_low_spells", 0)),
                elite_utility=float(f.get("elite_utility", 0.0)),
            )
            ml = int(f["max_level"])
            f_floor = max(f_floor, 2 if ml <= 2 else (3 if ml <= 4 else (4 if ml <= 6 else 5)))
        elif ftype == "five_factor":
            pts = score_five_factor(
                int(f.get("spell_equiv_level", 1)),
                base_b=f.get("base_b"),
                action_economy=f.get("action_economy", "action"),
                frequency=f.get("frequency", "daily_1"),
                no_concentration=f.get("no_concentration", "normal"),
                condition_discount=f.get("condition_discount", "general"),
                synergy_tax_rate=float(f.get("synergy_tax_rate", 0.0)),
            )
            if f.get("frequency") == "at_will_3_plus" or (
                f.get("no_concentration") == "major_buff_or_control" and int(f.get("spell_equiv_level", 1)) >= 3
            ):
                f_floor = max(f_floor, 6)
        else:
            pts = float(f["points"])

        floor_rank = max(floor_rank, f_floor)
        features_out.append({
            "name": f.get("name", ftype),
            "points": round(pts, 2),
            "floor_rank": f_floor,
            "affinity_tags": sorted(f_tags),
        })

    base_points = round(sum(x["points"] for x in features_out), 2)

    # Attunement Compression Tax (strong features >= 6.0 sorted desc; index 0 exempt; 2nd +4+12%; 3rd+ +5+15%)
    strong = sorted([x["points"] for x in features_out if x["points"] >= float(tax_cfg["strong_feature_threshold"])], reverse=True)
    compression_tax = 0.0
    for idx, val in enumerate(strong):
        if idx == 0:
            continue
        elif idx == 1:
            compression_tax += float(tax_cfg["second_feature_flat"]) + val * float(tax_cfg["second_feature_rate"])
        else:
            compression_tax += float(tax_cfg["third_plus_flat"]) + val * float(tax_cfg["third_plus_rate"])
    compression_tax = round(compression_tax, 2)
    gross_points = round(base_points + compression_tax, 2)

    # Flaws & Curses (max 2, max 30% discount, tier 3 lowers floor by max 1)
    flaw_ids = list(spec.get("flaw_ids", []))[: int(flaw_cfg["max_count"])]
    flaws_applied: list[dict[str, Any]] = []
    raw_flaw_deduct = 0.0
    floor_reduction = 0
    world_clock_required = False
    for fid in flaw_ids:
        if fid not in flaw_by_id:
            raise ValueError(f"Unknown flaw id: {fid}")
        fl = flaw_by_id[fid]
        flaws_applied.append(fl)
        raw_flaw_deduct += float(fl["deduction"])
        if fl.get("lowers_floor", 0) > 0:
            floor_reduction = 1  # Hard cap: never drop more than 1 rarity tier!
        if fl.get("hooks", {}).get("register_world_clock"):
            world_clock_required = True

    max_deduct = round(gross_points * float(flaw_cfg["max_discount_ratio"]), 2)
    effective_flaw_deduct = round(min(raw_flaw_deduct, max_deduct), 2)
    net_points = round(max(1.0, gross_points - effective_flaw_deduct), 2)
    effective_floor_rank = max(1, floor_rank - floor_reduction)

    # Domain-matched overclock bonus (Arcana + Artificer + affinity-matched Monster Core + Forge)
    oc = spec.get("overclock_inputs", {})
    arcana_bonus = 10 if int(oc.get("arcana_mod", 0)) >= 20 else (6 if int(oc.get("arcana_mod", 0)) >= 15 else (3 if int(oc.get("arcana_mod", 0)) >= 10 else 0))
    artificer_bonus = min(10, max(0, int(oc.get("artificer_bonus", 0))))
    forge_bonus = min(6, max(0, int(oc.get("legendary_forge_bonus", 0))))
    core_tags = set(oc.get("monster_core_affinity_tags", []))
    core_raw = int(oc.get("monster_core_bonus", 0))
    core_matched = bool(core_tags & item_affinity_tags) if core_raw > 0 else False
    core_bonus = core_raw if core_matched else 0
    total_oc_bonus = arcana_bonus + artificer_bonus + forge_bonus + core_bonus

    # Determine final rarity tier (respecting open floor & overclock cap!)
    chosen_rarity = None
    for r in rarities:
        if r["rank"] < effective_floor_rank:
            continue
        if r["id"] == "artifact":
            chosen_rarity = r
            break
        max_allowed = min(float(r["overclock_cap"]), float(r["max_pts"]) + total_oc_bonus)
        if net_points <= max_allowed:
            chosen_rarity = r
            break
    if chosen_rarity is None:
        chosen_rarity = rarities[-1]

    # Overclock delta, overflow rebate, gold (±25% by score) & 1/3 workdays
    if chosen_rarity["id"] == "artifact":
        return {
            "name": spec.get("name", "未命名神器"),
            "base_points": base_points,
            "compression_tax": compression_tax,
            "gross_points": gross_points,
            "flaw_deduction": effective_flaw_deduct,
            "net_points": net_points,
            "rarity": "artifact",
            "rarity_zh": chosen_rarity["name_zh"],
            "note": "總分達 125+ 或觸發神器推升條件：落入預留之神器獨立欄位（不可僅靠常規金幣鍛造）。",
            "features": features_out,
            "flaws": flaws_applied,
            "world_clock_required": world_clock_required,
        }

    std_min = float(chosen_rarity["min_pts"])
    std_max = float(chosen_rarity["max_pts"])
    delta = round(max(0.0, net_points - std_max), 2)
    max_delta = float(chosen_rarity["max_delta"])

    # Overflow conversion: every 2 unused/overflow overclock pts -> -5% gold/days (cap -40%)
    overflow_pts = max(0.0, total_oc_bonus - max_delta)
    overflow_discount_rate = min(0.40, int(overflow_pts // 2) * 0.05)

    # Linear position inside standard band (-0.25 at min to +0.25 at max)
    band_span = max(1.0, std_max - std_min)
    pos_ratio = min(1.0, max(0.0, (net_points - std_min) / band_span))
    scale_factor = 0.75 + 0.50 * pos_ratio

    base_gp = float(chosen_rarity["base_gp"]) * scale_factor
    base_days = float(chosen_rarity["base_days"]) * scale_factor

    # Anti-arbitrage overclock tax per delta point
    oc_gp_surcharge = 0.0
    oc_day_mult = 1.0
    overclock_dc = None
    if delta > 0 and max_delta > 0:
        next_diff = float(chosen_rarity["next_tier_gp"]) - float(chosen_rarity["base_gp"])
        oc_gp_surcharge = next_diff * (delta / max_delta) * 0.85
        oc_day_mult = 1.0 + 0.15 * delta
        overclock_dc = int(chosen_rarity["overclock_dc_base"]) + 2 * math.ceil(delta)

    final_gp = round((base_gp + oc_gp_surcharge) * (1.0 - overflow_discount_rate))
    final_days = max(1, math.ceil(base_days * oc_day_mult * (1.0 - overflow_discount_rate)))

    # Upgrade (100% credit) / Reforge (80% credit, 35% target days)
    upgrade_gp = None
    upgrade_days = None
    if spec.get("upgrade_from_gp"):
        old_gp = float(spec["upgrade_from_gp"])
        old_days = int(spec.get("upgrade_from_days", 0))
        upgrade_gp = max(0, round(final_gp - old_gp))
        upgrade_days = max(2, final_days - old_days)
    elif spec.get("reforge_from_gp"):
        old_gp = float(spec["reforge_from_gp"])
        upgrade_gp = max(0, round(final_gp - old_gp * 0.80))
        upgrade_days = max(2, math.ceil(float(chosen_rarity["base_days"]) * 0.35))

    return {
        "name": spec.get("name", "未命名魔裝"),
        "base_points": base_points,
        "compression_tax": compression_tax,
        "gross_points": gross_points,
        "flaw_deduction": effective_flaw_deduct,
        "net_points": net_points,
        "rarity": chosen_rarity["id"],
        "rarity_zh": chosen_rarity["name_zh"],
        "overclock_delta": delta,
        "overclock_bonus_total": total_oc_bonus,
        "core_affinity_matched": core_matched,
        "overflow_discount_rate": round(overflow_discount_rate, 2),
        "overclock_check_dc": overclock_dc,
        "final_gp": final_gp,
        "final_days_one_third": final_days,
        "guild_commission_gp": round(final_gp * 1.30),
        "guild_high_fame_gp": round(final_gp * 1.15),
        "black_market_gp": round(final_gp * 1.15),
        "upgrade_or_reforge_gp": upgrade_gp,
        "upgrade_or_reforge_days": upgrade_days,
        "world_clock_required": world_clock_required,
        "features": features_out,
        "flaws": [f["name_zh"] for f in flaws_applied],
    }


def evaluate_scroll(spell_level: int) -> dict[str, Any]:
    tbl = load_table("item_crafting.json")["scroll_crafting_one_third_days"]
    k = str(spell_level)
    if k not in tbl:
        raise ValueError("Scroll spell level must be 0..9")
    return {"spell_level": spell_level, "gp": tbl[k]["gp"], "workdays_one_third": tbl[k]["days"]}


def evaluate_custom_spell(spec: dict[str, Any]) -> dict[str, Any]:
    """4.2-C 6-Dimension Custom Spell Budgeter with N*2 days & 100*N^3 GP research cost."""
    cfg = load_table("item_crafting.json")["custom_spell_budget"]
    base_level = max(1, min(9, int(spec.get("target_level", 1))))
    is_aoe = bool(spec.get("is_aoe", False))
    dmg_type = str(spec.get("damage_type", "fire")).lower()
    save_ability = str(spec.get("save_ability", "DEX")).upper()
    attack_or_negates = bool(spec.get("attack_or_save_negates", False))
    control_tier = str(spec.get("control_tier", "none"))
    friendly_safe = bool(spec.get("friendly_fire_safe", False))
    action_type = str(spec.get("action_type", "action"))
    remove_conc = bool(spec.get("remove_concentration", False))
    touch_range = bool(spec.get("touch_range", False))
    risk_rebate = min(0.25, max(0.0, float(spec.get("costly_or_backlash_rebate", 0.0))))

    ctrl = cfg["control_tiers"].get(control_tier, cfg["control_tiers"]["none"])
    level_shift = 0.0
    if action_type in ("bonus_action", "reaction"):
        level_shift += float(cfg["bonus_or_reaction_level_shift"])
    if remove_conc and ctrl.get("requires_conc"):
        level_shift += float(cfg["remove_conc_level_shift"])

    honest_level = min(9, max(1, math.ceil(base_level + level_shift)))
    track = cfg["damage_tracks_avg"][str(honest_level)]
    dmg_budget = float(track["aoe"] if is_aoe else track["single"])

    # Apply multipliers
    if attack_or_negates:
        dmg_budget *= float(cfg["attack_or_negates_bonus_multiplier"])
    if dmg_type in cfg["premium_damage_types"]:
        dmg_budget *= float(cfg["premium_type_multiplier"])
    if (not attack_or_negates) and save_ability in cfg["premium_save_abilities"]:
        dmg_budget *= float(cfg["premium_save_multiplier"])
    dmg_budget *= float(ctrl["dmg_mult"])
    if is_aoe and friendly_safe:
        dmg_budget *= float(cfg["friendly_fire_safe_multiplier"])
    if touch_range:
        dmg_budget *= float(cfg["touch_range_bonus_multiplier"])
    if risk_rebate > 0:
        dmg_budget *= (1.0 + risk_rebate)

    dmg_budget = round(dmg_budget, 1)
    d6_equiv = max(1, round(dmg_budget / 3.5))
    d8_equiv = max(1, round(dmg_budget / 4.5))
    d10_equiv = max(1, round(dmg_budget / 5.5))

    return {
        "spell_name": spec.get("name", "未命名自創法術"),
        "requested_level": base_level,
        "recommended_honest_level": honest_level,
        "requires_concentration": bool(ctrl.get("requires_conc") and not remove_conc),
        "allowed_avg_damage": dmg_budget,
        "suggested_dice": {"d6": f"{d6_equiv}d6", "d8": f"{d8_equiv}d8", "d10": f"{d10_equiv}d10"},
        "research_days": honest_level * 2,
        "research_gp": 100 * (honest_level ** 3),
        "final_check_dc": 10 + 2 * honest_level,
        "on_fail_mishap_rule": f"絕不報廢；抽一組費倫火花事故，多耗 20% 耗材（+{round(100 * (honest_level ** 3) * 0.2)} GP）並補做 {math.ceil(honest_level / 2)} 天除錯即定稿。",
    }
