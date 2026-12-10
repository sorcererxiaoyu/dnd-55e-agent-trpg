"""100% Hidden Objective-Factor World Oracle, 3-Pool Faerun Sparks Engine, and 7th-Level Teleport D100."""

from __future__ import annotations

import datetime as dt
import random
from typing import Any

from .dice import roll_d100, roll_expr
from .paths import SECRET_STATE_DIR, load_table, read_json, write_json

ORACLE_LOG_PATH = SECRET_STATE_DIR / "oracle_log.json"


def _append_oracle_log(entry: dict[str, Any]) -> None:
    log = read_json(ORACLE_LOG_PATH, {"entries": [], "frozen_keys": {}})
    log.setdefault("entries", []).append(entry)
    write_json(ORACLE_LOG_PATH, log)


def oracle_ask(
    question: str,
    base_prob: int,
    modifiers: list[dict[str, Any]] | None = None,
    *,
    freeze_key: str | None = None,
    rng: random.Random | None = None,
) -> dict[str, Any]:
    """Objective-factor 100% hidden oracle with result freezing (prevents save-scumming / DM favoritism)."""
    log = read_json(ORACLE_LOG_PATH, {"entries": [], "frozen_keys": {}})
    frozen = log.setdefault("frozen_keys", {})
    if freeze_key and freeze_key in frozen:
        return {"already_frozen": True, **frozen[freeze_key]}

    mods = modifiers or []
    delta = sum(int(m.get("delta", 0)) for m in mods)
    final_prob = max(5, min(95, int(base_prob) + delta))
    d100 = roll_d100(rng)
    yes = d100 <= final_prob
    extreme = (yes and d100 <= max(1, final_prob // 5)) or ((not yes) and d100 >= 100 - max(1, (100 - final_prob) // 5))

    if yes and extreme:
        verdict = "大是（Yes, and...）"
    elif yes:
        verdict = "是（Yes）"
    elif extreme:
        verdict = "大否（No, and...）"
    else:
        verdict = "否（No）"

    record = {
        "timestamp": dt.datetime.now().isoformat(timespec="seconds"),
        "type": "world_oracle",
        "freeze_key": freeze_key,
        "question": question,
        "base_prob": base_prob,
        "modifiers": mods,
        "final_prob": final_prob,
        "hidden_d100": d100,
        "yes": yes,
        "extreme": extreme,
        "verdict": verdict,
    }
    log.setdefault("entries", []).append(record)
    if freeze_key:
        frozen[freeze_key] = record
    write_json(ORACLE_LOG_PATH, log)
    return record


def _weighted_choice(weights_map: dict[str, float], rng: random.Random) -> str:
    items = [(k, float(v)) for k, v in weights_map.items() if float(v) > 0]
    total = sum(v for _, v in items)
    pick = rng.uniform(0.0, total)
    acc = 0.0
    for k, v in items:
        acc += v
        if pick <= acc:
            return k
    return items[-1][0]


def draw_sparks(
    mood: str = "casual_day",
    scope: str = "any",
    *,
    low_stakes_daily: bool = True,
    check_daily_twist: bool = False,
    rng: random.Random | None = None,
) -> dict[str, Any]:
    """3-pool weighted Faerun Spark Engine (140x140) with scope filtering & scale downsizing."""
    r = rng or random.SystemRandom()
    data = load_table("sparks.json")
    meta = data["meta"]

    if check_daily_twist:
        twist_roll = r.random()
        threshold = float(meta.get("daily_twist_chance", 0.30))
        if twist_roll > threshold:
            entry = {
                "timestamp": dt.datetime.now().isoformat(timespec="seconds"),
                "type": "spark_twist_check",
                "mood": mood,
                "scope": scope,
                "triggered": False,
            }
            _append_oracle_log(entry)
            return {"triggered": False, "note": "今日日常平靜無事，無突發隨機火花。"}

    pool_weights = meta["pool_weights_by_mood"].get(mood, meta["pool_weights_by_mood"]["casual_day"])
    chosen_theme_pool = _weighted_choice(pool_weights, r)

    eligible_themes = [
        t for t in data["themes"]
        if t["pool"] == chosen_theme_pool and (scope == "any" or t.get("scope", "any") in ("any", scope))
    ]
    if not eligible_themes:
        eligible_themes = [t for t in data["themes"] if t["pool"] == chosen_theme_pool]
    theme = r.choice(eligible_themes)

    # Cross-pool action rule: if special theme drawn, 70% same pool / 30% standard pool.
    if chosen_theme_pool != "standard":
        same_prob = float(meta["cross_pool_action_rule"]["when_special_theme_drawn"]["same_pool_action"])
        action_pool = chosen_theme_pool if r.random() <= same_prob else "standard"
    else:
        action_pool = "standard"

    eligible_actions = [a for a in data["actions"] if a["pool"] == action_pool]
    action = r.choice(eligible_actions)

    downsize_hint = None
    if low_stakes_daily and theme.get("high_scale"):
        downsize_hint = "此主題屬高規格（high_scale）且處於日常低危情境：請依規則執行『規模降維解讀』（化為傳聞、報紙頭條、小規模異常或邊緣線索），勿空降毀城級災難。"

    res = {
        "timestamp": dt.datetime.now().isoformat(timespec="seconds"),
        "type": "spark_draw",
        "triggered": True,
        "mood": mood,
        "scope": scope,
        "action": action,
        "theme": theme,
        "downsize_hint": downsize_hint,
        "discipline": "原則上兩詞必須全數自然融入劇情；若確與現場嚴重邏輯衝突，最多經引擎重抽 1 個詞並留存紀錄，嚴禁悄悄無視。",
    }
    _append_oracle_log(res)
    return res


def reroll_spark_word(field: str, mood: str = "casual_day", scope: str = "any", rng: random.Random | None = None) -> dict[str, Any]:
    """Logged single-word reroll (max 1 word per event per 2.3 discipline)."""
    if field not in ("action", "theme"):
        raise ValueError("field must be 'action' or 'theme'")
    drawn = draw_sparks(mood=mood, scope=scope, rng=rng)
    word = drawn[field]
    rec = {
        "timestamp": dt.datetime.now().isoformat(timespec="seconds"),
        "type": "spark_logged_reroll",
        "rerolled_field": field,
        "new_word": word,
        "note": "已記錄單詞重抽（本事件不可再重抽）。",
    }
    _append_oracle_log(rec)
    return rec


def teleport_roll(familiarity: str, distance_miles: float = 100.0, rng: random.Random | None = None) -> dict[str, Any]:
    """5.5e 7th-level Teleport 100% hidden D100 with Mishap 3d10 force loop & off-target drift."""
    r = rng or random.SystemRandom()
    enc = load_table("encounters.json")
    table = enc["teleport_d100_table"]
    if familiarity not in table:
        raise ValueError(f"Unknown familiarity '{familiarity}'. Valid: {list(table.keys())}")

    bands = table[familiarity]
    total_mishap_dmg = 0
    mishap_count = 0
    rolls_log: list[dict[str, Any]] = []
    outcome = "on_target"

    while True:
        d100 = roll_d100(r)
        matched = "on_target"
        for k, (lo, hi) in bands.items():
            if lo <= d100 <= hi:
                matched = k
                break
        rolls_log.append({"d100": d100, "outcome": matched})
        outcome = matched
        if matched == "mishap":
            mishap_count += 1
            dmg = roll_expr("3d10", rng=r)
            total_mishap_dmg += dmg["total"]
            rolls_log[-1]["mishap_damage"] = dmg["total"]
            if mishap_count >= 10:
                break
        else:
            break

    off_target_miles = 0.0
    drift_dir = None
    if outcome == "off_target":
        pct = roll_expr("1d10", rng=r)["total"] * roll_expr("1d10", rng=r)["total"]
        off_target_miles = round(distance_miles * (pct / 100.0), 1)
        drift_dir = r.choice(["北", "東北", "東", "東南", "南", "西南", "西", "西北"])

    secret_record = {
        "timestamp": dt.datetime.now().isoformat(timespec="seconds"),
        "type": "teleport_d100",
        "familiarity": familiarity,
        "rolls": rolls_log,
        "final_outcome": outcome,
        "mishap_count": mishap_count,
        "total_mishap_force_damage": total_mishap_dmg,
        "off_target_miles": off_target_miles,
        "drift_direction": drift_dir,
    }
    _append_oracle_log(secret_record)

    cue_map = {
        "on_target": "空間摺疊驟然收合，腳底傳來預期的觸感——精準抵達目標地點。",
        "off_target": f"光芒散去後，周遭景緻與記憶並不一致——偏離目標方向約 {drift_dir} 方 {off_target_miles} 哩。",
        "similar_area": "你們落在一處視覺或主題與目的地極為相似的陌生區域（非原本目標點）。",
        "mishap": "空間撕裂震盪，每人承受猛烈力場撕扯！",
    }
    return {
        "outcome": outcome,
        "mishap_force_damage_each": total_mishap_dmg,
        "off_target_miles": off_target_miles,
        "drift_direction": drift_dir,
        "dm_narrative_cue": cue_map.get(outcome, ""),
        "hidden_log_path": "state/dm_secret/oracle_log.json",
    }
