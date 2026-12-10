"""Dual-track Harptos Calendar, silent timers, seasonal weather, and World Clocks."""

from __future__ import annotations

import random
from typing import Any

from .paths import SECRET_STATE_DIR, STATE_DIR, load_table, read_json, write_json

WORLD_PATH = STATE_DIR / "world.json"
CLOCKS_PATH = SECRET_STATE_DIR / "world_clocks.json"


def is_shieldmeet_year(year: int) -> bool:
    """Shieldmeet occurs on Campaign Years 1, 5, 9, ..."""
    return year >= 1 and ((year - 1) % 4 == 0)


def build_year_day_table(year: int, cal: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    cal = cal or load_table("harptos_calendar.json")
    days: list[dict[str, Any]] = []
    for m in cal["months"]:
        for d in range(1, cal["days_per_month"] + 1):
            days.append({
                "kind": "month_day",
                "month": m["index"],
                "day": d,
                "formal_zh": m["formal_zh"],
                "common_zh": m["common_zh"],
                "en": m["en"],
                "season": m["season"],
                "holiday_id": None,
                "holiday_zh": None,
            })
        if m.get("after_holiday"):
            hol = m["after_holiday"]
            days.append({
                "kind": "holiday",
                "month": m["index"],
                "day": 0,
                "formal_zh": hol["name_zh"],
                "common_zh": hol["name_zh"],
                "en": hol["name_en"],
                "season": m["season"],
                "holiday_id": hol["id"],
                "holiday_zh": hol["name_zh"],
            })
            if hol["id"] == cal["shieldmeet_rule"]["after_holiday_id"] and is_shieldmeet_year(year):
                sm = cal["shieldmeet_rule"]["holiday"]
                days.append({
                    "kind": "holiday",
                    "month": m["index"],
                    "day": 0,
                    "formal_zh": sm["name_zh"],
                    "common_zh": sm["name_zh"],
                    "en": sm["name_en"],
                    "season": sm["season"],
                    "holiday_id": sm["id"],
                    "holiday_zh": sm["name_zh"],
                })
    return days


def date_to_absolute_day(year: int, day_of_year: int) -> int:
    total = 0
    for y in range(1, year):
        total += 366 if is_shieldmeet_year(y) else 365
    return total + day_of_year


def get_day_info(year: int, day_of_year: int, cal: dict[str, Any] | None = None) -> dict[str, Any]:
    cal = cal or load_table("harptos_calendar.json")
    table = build_year_day_table(year, cal)
    idx = max(1, min(day_of_year, len(table))) - 1
    info = dict(table[idx])
    info["year"] = year
    info["day_of_year"] = idx + 1
    info["year_length"] = len(table)
    return info


def format_date_header(world: dict[str, Any], register: str = "common") -> str:
    cal = load_table("harptos_calendar.json")
    t = world["time"]
    info = get_day_info(t["year"], t["day_of_year"], cal)
    period = cal["periods"][t["period_index"] % len(cal["periods"])]
    weather_key = world.get("weather", {}).get("state", "clear")
    weather_zh = cal["weather_states"].get(weather_key, {}).get("name_zh", weather_key)
    loc = world.get("current_location", {}).get("name", "未指定地點")
    env_note = world.get("current_location", {}).get("env_note", "")
    env_str = f"{loc}・{weather_zh}" + (f"、{env_note}" if env_note else "")

    if info["kind"] == "holiday":
        date_str = f"{info['holiday_zh']}"
    else:
        month_label = info["common_zh"] if register == "common" else info["formal_zh"]
        date_str = f"{info['month']:02d} 月（{month_label}）{info['day']:02d} 日"

    return (
        f"【時間與環境】：第 {t['year']} 年｜{date_str}・{period['name_zh']}"
        f"｜冒險第 {t['campaign_day']} 天｜{env_str}"
    )


def _step_weather(current_state: str, season: str, cal: dict[str, Any], rng: random.Random | None = None) -> str:
    r = rng or random.SystemRandom()
    season_table = cal["weather_transitions"].get(season, cal["weather_transitions"]["spring"])
    weights_map = season_table.get(current_state)
    if not weights_map:
        weights_map = next(iter(season_table.values()))
    states = list(weights_map.keys())
    weights = [weights_map[s] for s in states]
    total = sum(weights)
    pick = r.uniform(0, total)
    acc = 0.0
    for s, w in zip(states, weights):
        acc += w
        if pick <= acc:
            return s
    return states[-1]


def advance_time(
    world: dict[str, Any],
    *,
    periods: int = 0,
    minutes: int = 0,
    days: int = 0,
    minor_actions: int = 0,
    rng: random.Random | None = None,
) -> dict[str, Any]:
    """Advance dual-track Harptos time, tick silent timers, weather, and world clocks."""
    cal = load_table("harptos_calendar.json")
    t = world["time"]
    events: list[str] = []
    expired_timers: list[dict[str, Any]] = []
    triggered_clocks: list[dict[str, Any]] = []

    # 1. Minor actions can organically roll into next period at 5 actions.
    if minor_actions > 0:
        t["minor_action_count"] = t.get("minor_action_count", 0) + minor_actions
        while t["minor_action_count"] >= 5:
            t["minor_action_count"] -= 5
            periods += 1

    # 2. Convert periods/days into total period shifts and elapsed minutes.
    total_periods = periods + days * 6
    elapsed_minutes = minutes
    if total_periods > 0:
        # Estimate elapsed minutes from period durations if minutes wasn't explicitly set.
        if minutes == 0:
            cur_p = t["period_index"]
            for i in range(total_periods):
                p_info = cal["periods"][(cur_p + i) % 6]
                elapsed_minutes += p_info["duration_hours"] * 60
        t["minor_action_count"] = 0
    elif minutes > 0:
        t["silent_minutes_acc"] = t.get("silent_minutes_acc", 0) + minutes
        cur_dur = cal["periods"][t["period_index"] % 6]["duration_hours"] * 60
        while t["silent_minutes_acc"] >= cur_dur:
            t["silent_minutes_acc"] -= cur_dur
            total_periods += 1
            cur_dur = cal["periods"][(t["period_index"] + total_periods) % 6]["duration_hours"] * 60

    old_period = t["period_index"]
    old_campaign_day = t["campaign_day"]
    days_crossed = 0

    for _ in range(total_periods):
        t["period_index"] += 1
        if t["period_index"] >= 6:
            t["period_index"] = 0
            days_crossed += 1
            t["campaign_day"] += 1
            t["day_of_year"] += 1
            year_len = 366 if is_shieldmeet_year(t["year"]) else 365
            if t["day_of_year"] > year_len:
                t["day_of_year"] = 1
                t["year"] += 1
        # Smooth seasonal weather update every 2 periods.
        t["weather_tick"] = t.get("weather_tick", 0) + 1
        if t["weather_tick"] >= 2:
            t["weather_tick"] = 0
            day_info = get_day_info(t["year"], t["day_of_year"], cal)
            old_w = world.get("weather", {}).get("state", "clear")
            new_w = _step_weather(old_w, day_info["season"], cal, rng)
            world.setdefault("weather", {})["state"] = new_w
            if new_w != old_w:
                w_zh = cal["weather_states"][new_w]["name_zh"]
                events.append(f"天候平滑轉變：{cal['weather_states'].get(old_w, {}).get('name_zh', old_w)} → {w_zh}")

    t["total_elapsed_minutes"] = t.get("total_elapsed_minutes", 0) + elapsed_minutes

    # 3. Tick silent minute timers (torches, spell durations, armor donning, organic decay).
    weather_meta = cal["weather_states"].get(world.get("weather", {}).get("state", "clear"), {})
    remaining_timers: list[dict[str, Any]] = []
    warnings: list[str] = []
    for timer in world.get("active_timers", []):
        if weather_meta.get("extinguish_torches") and timer.get("type") == "torch" and timer.get("outdoor", True):
            expired_timers.append({**timer, "reason": "遭狂風暴雨／暴風雪澆熄"})
            events.append(f"露天火把【{timer.get('name', '火把')}】遭惡劣天候澆熄！")
            continue
        rem = timer.get("remaining_minutes", 0) - elapsed_minutes
        if rem <= 0:
            expired_timers.append({**timer, "reason": "時間耗盡"})
            events.append(f"計時結束：【{timer.get('name')}】效果已耗盡。")
        else:
            timer["remaining_minutes"] = rem
            if rem <= timer.get("warn_at_minutes", 10):
                warnings.append(f"【{timer.get('name')}】瀕臨耗盡（剩餘約 {rem} 分鐘）")
            remaining_timers.append(timer)
    world["active_timers"] = remaining_timers

    # 4. World Clocks & Offscreen Evolution (5-7 day faction evolution + 10-day contract refresh).
    clocks_data = read_json(CLOCKS_PATH, {"scheduled_events": [], "doom_clocks": [], "ignored_hooks": []})
    abs_now = date_to_absolute_day(t["year"], t["day_of_year"])
    for ev in clocks_data.get("scheduled_events", []):
        if ev.get("triggered"):
            continue
        ev_abs = date_to_absolute_day(ev.get("year", t["year"]), ev.get("day_of_year", 1))
        ev_p = ev.get("period_index", 0)
        if abs_now > ev_abs or (abs_now == ev_abs and t["period_index"] >= ev_p):
            ev["triggered"] = True
            triggered_clocks.append({"type": "scheduled", **ev})

    if days_crossed > 0:
        for dc in clocks_data.get("doom_clocks", []):
            if dc.get("completed") or dc.get("paused"):
                continue
            interval = max(1, int(dc.get("advance_every_days", 6)))
            dc["days_acc"] = dc.get("days_acc", 0) + days_crossed
            while dc["days_acc"] >= interval and dc["current"] < dc["max"]:
                dc["days_acc"] -= interval
                dc["current"] += 1
                stage_note = ""
                stages = dc.get("stages", [])
                if 0 <= dc["current"] - 1 < len(stages):
                    stage_note = stages[dc["current"] - 1]
                triggered_clocks.append({
                    "type": "doom_clock",
                    "id": dc["id"],
                    "name": dc["name"],
                    "progress": f"{dc['current']}/{dc['max']}",
                    "stage_note": stage_note,
                })
                if dc["current"] >= dc["max"]:
                    dc["completed"] = True

        # 5-7 day offscreen hook evolution & 10-day tenday contract refresh signals.
        t["offscreen_acc_days"] = t.get("offscreen_acc_days", 0) + days_crossed
        if t["offscreen_acc_days"] >= 6:
            t["offscreen_acc_days"] -= 6
            events.append("[幕後世界演變觸發] 已過 6 日：請對活躍勢力或被無視鉤子執行一次客觀神諭＋火花演變。")

        t["tenday_acc_days"] = t.get("tenday_acc_days", 0) + days_crossed
        if t["tenday_acc_days"] >= 10:
            t["tenday_acc_days"] -= 10
            events.append("[每旬案源新陳代謝觸發] 已滿 1 旬（10 天）：舊案源結算並依區域三指標注入新案源。")

        write_json(CLOCKS_PATH, clocks_data)

    period_changed = (t["period_index"] != old_period) or (t["campaign_day"] != old_campaign_day)
    return {
        "header": format_date_header(world),
        "period_changed": period_changed,
        "days_crossed": days_crossed,
        "elapsed_minutes": elapsed_minutes,
        "events": events,
        "warnings": warnings,
        "expired_timers": expired_timers,
        "triggered_clocks": triggered_clocks,
        "weather": world.get("weather", {}),
        "day_info": get_day_info(t["year"], t["day_of_year"], cal),
    }


def days_since(world: dict[str, Any], past_campaign_day: int) -> int:
    return int(world["time"]["campaign_day"]) - int(past_campaign_day)
