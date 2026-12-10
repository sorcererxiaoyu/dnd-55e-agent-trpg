"""1.3 Multi-Day Python Travel Loop, 5.5e Pace & Exhaustion, Mounts, and 6 Auto-Interrupt Triggers."""

from __future__ import annotations

import math
import random
from typing import Any

from .dice import ability_mod, roll_d20, roll_d100
from .paths import STATE_DIR, load_table, read_json, write_json
from .query import compute_encumbrance, sync_public_party
from .world_time import advance_time, format_date_header

WORLD_PATH = STATE_DIR / "world.json"
PARTY_PATH = STATE_DIR / "party.json"

PACE_MILES = {"slow": 18.0, "normal": 24.0, "fast": 30.0}


def run_travel(
    destination: str,
    distance_miles: float,
    *,
    pace: str = "normal",
    terrain: str = "road_trade",
    hours_per_day: int = 8,
    waystations_at_miles: list[float] | None = None,
    forage_available: bool = True,
    special_mount_cruise_kmh: float | None = None,
    rng: random.Random | None = None,
) -> dict[str, Any]:
    """Simulate multi-day overland/aerial travel with all 6 mandatory auto-interrupts."""
    r = rng or random.SystemRandom()
    world = read_json(WORLD_PATH)
    party = read_json(PARTY_PATH)
    cal = load_table("harptos_calendar.json")
    enc_table = load_table("encounters.json")["terrain_travel"]
    t_info = enc_table.get(terrain, enc_table["road_trade"])

    if not world or not party:
        raise RuntimeError("請先執行 init 初始化存檔。")

    waystations = sorted(float(x) for x in (waystations_at_miles or []))
    traveled = 0.0
    days_log: list[dict[str, Any]] = []
    interrupt: dict[str, Any] | None = None

    members = [m for m in party.get("members", []) if m.get("present", True)]
    # Check encumbrance speed penalty forcing slow pace (1.3 rule)
    effective_pace = pace
    for m in members:
        enc = compute_encumbrance(m)
        base_spd = int(m.get("speed_ft", 30))
        if enc["speed_penalty_ft"] <= -(base_spd // 2):
            effective_pace = "slow"
            break

    max_days = 60
    for day_idx in range(1, max_days + 1):
        weather_key = world.get("weather", {}).get("state", "clear")
        w_meta = cal["weather_states"].get(weather_key, {})

        # 4. Pre-check severe weather redline
        if w_meta.get("travel_interrupt") and day_idx > 1:
            interrupt = {
                "category": "4_logistics_weather_redline",
                "reason": f"天氣突轉惡劣（{w_meta.get('name_zh')}），觸發旅行自動急停！",
            }
            break

        # Compute daily miles
        if special_mount_cruise_kmh and special_mount_cruise_kmh > 0:
            # Special mythic/flying mount cruise (e.g. 140 km/h -> ~87 mph * hours_per_day)
            daily_miles = round((special_mount_cruise_kmh / 1.60934) * hours_per_day, 1)
        else:
            base_m = PACE_MILES.get(effective_pace, 24.0)
            pace_scale = hours_per_day / 8.0
            terrain_mult = 0.75 if terrain in ("forest_wild", "mountain_pass") else 1.0
            weather_mult = 0.75 if w_meta.get("travel_pace_penalty", 0) >= 1 else 1.0
            daily_miles = round(base_m * pace_scale * terrain_mult * weather_mult, 1)

        # Check waystation arrival before completing full day
        next_ws = next((ws for ws in waystations if traveled < ws <= traveled + daily_miles), None)
        if next_ws is not None:
            traveled = next_ws
            time_res = advance_time(world, periods=3, rng=r)
            days_log.append({"day": day_idx, "miles": round(traveled, 1), "note": f"抵達中途驛站／村鎮（{traveled}/{distance_miles} 哩）"})
            interrupt = {
                "category": "3_waystation_arrival",
                "reason": f"抵達中途村鎮／驛站（累計行進 {traveled} 哩），交由玩家決定補給、寄養馬匹或留宿。",
            }
            break

        # Forced march > 8h CON save (2024 Exhaustion)
        forced_march_notes: list[str] = []
        exhaustion_triggered = False
        if hours_per_day > 8:
            for extra_h in range(1, hours_per_day - 7):
                dc = 10 + extra_h
                for m in members:
                    con_mod = ability_mod(m.get("abilities", {}).get("CON", 10))
                    sv = roll_d20(con_mod, rng=r)
                    if sv["total"] < dc:
                        m["exhaustion"] = min(6, int(m.get("exhaustion", 0)) + 1)
                        exhaustion_triggered = True
                        forced_march_notes.append(f"{m['name']} 強行軍第 {8+extra_h} 小時體質豁免失敗（{sv['formula']} vs DC {dc}）→ 力竭 {m['exhaustion']} 層")

        # Deduct rations/water & standard mount feed (exempt if special singularity mount!)
        low_supply_warnings: list[str] = []
        for m in members:
            for it in m.get("inventory", []):
                if "口糧" in it.get("name", "") and it.get("qty", 0) > 0:
                    it["qty"] = max(0, int(it["qty"]) - 1)
                    if it["qty"] <= 1:
                        low_supply_warnings.append(f"{m['name']} 口糧剩餘 {it['qty']} 天")
                    break
            if not special_mount_cruise_kmh:
                for mt in m.get("mounts", []):
                    if mt.get("exempt_from_feed"):
                        continue
                    if not forage_available or world.get("weather", {}).get("state") in ("snow", "blizzard"):
                        mt["feed_days"] = max(0, int(mt.get("feed_days", 0)) - 1)
                        if mt["feed_days"] <= 1:
                            low_supply_warnings.append(f"坐騎【{mt.get('name')}】飼料剩餘 {mt['feed_days']} 天")

        # Advance 1 full day (6 periods)
        time_res = advance_time(world, days=1, rng=r)

        # 5. Check world clocks
        if time_res.get("triggered_clocks"):
            traveled = min(distance_miles, traveled + daily_miles)
            days_log.append({"day": day_idx, "miles": round(traveled, 1), "note": "觸發世界時鐘事件"})
            interrupt = {
                "category": "5_world_clock_triggered",
                "reason": "旅途期間跨過世界時鐘關鍵節點！",
                "clocks": time_res["triggered_clocks"],
            }
            break

        # 1 & 2. Encounter & Landmark check (scaled by regional threat & pace)
        region_threat = 2
        if world.get("regions"):
            region_threat = next(iter(world["regions"].values())).get("threat", 2)
        enc_chance = min(85, int(t_info.get("base_daily_encounter_chance", 25)) + region_threat * 4)
        enc_roll = roll_d100(r)
        if enc_roll <= enc_chance:
            traveled = min(distance_miles, traveled + round(daily_miles * 0.5, 1))
            is_hostile = roll_d100(r) <= 65
            if is_hostile:
                desc = r.choice(t_info["hostile_encounters"])
                early_warn = effective_pace == "slow"
                days_log.append({"day": day_idx, "miles": round(traveled, 1), "note": f"遭遇危機：{desc}"})
                interrupt = {
                    "category": "1_hostile_encounter",
                    "reason": f"途中遭遇危機：{desc}",
                    "early_warning_stealth_advantage": early_warn,
                    "note": "慢速警戒提前發現，玩家擁有先手繞路／埋伏／交涉權！" if early_warn else "直接遭遇，請進入戰前緩衝！",
                }
            else:
                desc = r.choice(t_info["landmarks_and_discoveries"])
                days_log.append({"day": day_idx, "miles": round(traveled, 1), "note": f"路途奇遇：{desc}"})
                interrupt = {
                    "category": "2_landmark_or_discovery",
                    "reason": f"發現路途奇遇／地標：{desc}",
                }
            break

        traveled = min(distance_miles, traveled + daily_miles)
        days_log.append({
            "day": day_idx,
            "date": time_res["header"],
            "miles_total": round(traveled, 1),
            "forced_march": forced_march_notes,
            "note": "平安推進並依守夜班表自動紮營過夜",
        })

        # 6. Destination reached
        if traveled >= distance_miles:
            interrupt = {
                "category": "6_destination_reached",
                "reason": f"歷經 {day_idx} 日平安抵達目的地【{destination}】！",
            }
            break

        # 4. Logistics or exhaustion redline
        if low_supply_warnings or exhaustion_triggered:
            interrupt = {
                "category": "4_logistics_weather_redline",
                "reason": "觸發後勤或力竭紅線，自動急停交由玩家處置！",
                "warnings": low_supply_warnings + forced_march_notes,
            }
            break

    write_json(WORLD_PATH, world)
    write_json(PARTY_PATH, party)
    sync_public_party(party, world)

    return {
        "destination": destination,
        "effective_pace": effective_pace,
        "distance_target_miles": distance_miles,
        "distance_traveled_miles": round(traveled, 1),
        "remaining_miles": round(max(0.0, distance_miles - traveled), 1),
        "days_elapsed": len(days_log),
        "interrupt": interrupt,
        "time_header": format_date_header(world),
        "days_log": days_log,
    }
