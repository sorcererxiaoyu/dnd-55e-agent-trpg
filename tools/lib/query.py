"""Read-only character/party queries, Variant Encumbrance, and public state syncing."""

from __future__ import annotations

from typing import Any

from .dice import ability_mod
from .paths import PUBLIC_STATE_DIR, STATE_DIR, read_json, write_json
from .world_time import format_date_header

PARTY_PATH = STATE_DIR / "party.json"
WORLD_PATH = STATE_DIR / "world.json"
QUESTS_PATH = STATE_DIR / "quests.json"
PUBLIC_PARTY_PATH = PUBLIC_STATE_DIR / "party_public.json"


def compute_wound_tier(hp: int, hp_max: int) -> str:
    if hp <= 0:
        return "倒地／瀕死"
    if hp_max <= 0:
        return "完好"
    ratio = hp / hp_max
    if ratio >= 0.90:
        return "完好"
    if ratio >= 0.50:
        return "輕傷"
    if ratio >= 0.25:
        return "重傷"
    return "瀕死"


def compute_encumbrance(member: dict[str, Any]) -> dict[str, Any]:
    """5.5e Variant Encumbrance (5x / 10x / 15x STR) + 50 coins = 1 lb + Drop Pack support."""
    str_score = int(member.get("abilities", {}).get("STR", 10))
    pack_dropped = bool(member.get("pack_dropped", False))

    item_weight = 0.0
    pack_weight = 0.0
    for it in member.get("inventory", []):
        w = float(it.get("weight_lb", 0.0)) * int(it.get("qty", 1))
        if it.get("in_backpack", False):
            pack_weight += w
        else:
            item_weight += w

    coins = member.get("coins", {})
    total_coins = sum(int(coins.get(c, 0)) for c in ("cp", "sp", "ep", "gp", "pp"))
    coin_weight = round(total_coins / 50.0, 2)
    carried_weight = round(item_weight + coin_weight + (0.0 if pack_dropped else pack_weight), 2)

    t1 = str_score * 5.0
    t2 = str_score * 10.0
    t3 = str_score * 15.0

    if carried_weight > t3:
        tier = "無法移動（超限）"
        speed_penalty = -999
        disadvantage = True
    elif carried_weight > t2:
        tier = "重載（速度 -20 呎，力/敏/體檢定與攻擊豁免劣勢）"
        speed_penalty = -20
        disadvantage = True
    elif carried_weight > t1:
        tier = "輕載（速度 -10 呎）"
        speed_penalty = -10
        disadvantage = False
    else:
        tier = "正常負重"
        speed_penalty = 0
        disadvantage = False

    return {
        "carried_lb": carried_weight,
        "pack_lb": round(pack_weight, 2),
        "coin_weight_lb": coin_weight,
        "pack_dropped": pack_dropped,
        "thresholds_lb": {"encumbered": t1, "heavily_encumbered": t2, "max_carry": t3},
        "tier": tier,
        "speed_penalty_ft": speed_penalty,
        "physical_disadvantage": disadvantage,
    }


def sync_public_party(party: dict[str, Any] | None = None, world: dict[str, Any] | None = None) -> dict[str, Any]:
    """Write strictly public, spoiler-free party summary to state/public/party_public.json."""
    party = party if party is not None else read_json(PARTY_PATH, {"members": []})
    world = world if world is not None else read_json(WORLD_PATH, {})
    public_members: list[dict[str, Any]] = []

    for m in party.get("members", []):
        enc = compute_encumbrance(m)
        # Filter out hidden curses or DM-secret notes on items!
        pub_inv = []
        for it in m.get("inventory", []):
            pub_inv.append({
                "name": it.get("name"),
                "qty": it.get("qty", 1),
                "weight_lb": it.get("weight_lb", 0),
                "equipped": it.get("equipped", False),
                "attuned": it.get("attuned", False),
                "in_backpack": it.get("in_backpack", False),
                "stolen": it.get("stolen", False),
                "notes": it.get("public_notes", ""),
            })
        pub_m = {
            "id": m.get("id"),
            "name": m.get("name"),
            "symbol": m.get("symbol", "◆"),
            "role": m.get("role", "pc"),
            "present": m.get("present", True),
            "portrait": m.get("portrait", ""),
            "classes": m.get("classes", []),
            "total_level": m.get("total_level", 1),
            "xp": m.get("xp", 0),
            "ac": m.get("ac", 10),
            "hp": m.get("hp", 1),
            "hp_max": m.get("hp_max", 1),
            "temp_hp": m.get("temp_hp", 0),
            "wound_tier": compute_wound_tier(m.get("hp", 1), m.get("hp_max", 1)),
            "speed_ft": m.get("speed_ft", 30),
            "exhaustion": m.get("exhaustion", 0),
            "conditions": m.get("conditions", []),
            "concentration": m.get("concentration"),
            "abilities": m.get("abilities", {}),
            "spell_slots": m.get("spell_slots", {}),
            "resources": m.get("resources", {}),
            "hit_dice_20": m.get("hit_dice_20", {}),
            "attunement_max": m.get("attunement_max", 3),
            "coins": m.get("coins", {}),
            "encumbrance": enc,
            "inventory": pub_inv,
            "teleport_sigils": m.get("teleport_sigils", []),
            "debts": m.get("debts", []),
        }
        # Deliberately NEVER include death_saves counts or hidden curses in public JSON.
        public_members.append(pub_m)

    payload = {
        "time_header": format_date_header(world) if world.get("time") else "",
        "location": world.get("current_location", {}),
        "weather": world.get("weather", {}),
        "members": public_members,
    }
    write_json(PUBLIC_PARTY_PATH, payload)
    return payload


def run_query(kind: str) -> str:
    party = read_json(PARTY_PATH, {"members": []})
    world = read_json(WORLD_PATH, {})
    quests = read_json(QUESTS_PATH, {"active": [], "leads": [], "factions": {}})
    members = party.get("members", [])
    pc = next((m for m in members if m.get("role") == "pc"), members[0] if members else None)

    if kind == "time":
        if not world.get("time"):
            return "尚未初始化世界時間（請先執行 `init`）。"
        lines = [format_date_header(world)]
        timers = world.get("active_timers", [])
        if timers:
            lines.append("【進行中計時器】")
            for tm in timers:
                lines.append(f"  - {tm.get('name')}：剩餘約 {tm.get('remaining_minutes')} 分鐘")
        else:
            lines.append("【進行中計時器】：無")
        last_lr = world.get("time", {}).get("last_long_rest_minute")
        now_m = world.get("time", {}).get("total_elapsed_minutes", 0)
        if last_lr is not None:
            rem_cd = max(0, 1440 - (now_m - last_lr))
            lines.append(f"【長休 24 小時冷卻】：{'已就緒' if rem_cd == 0 else f'還需約 {rem_cd // 60} 小時 {rem_cd % 60} 分鐘'}")
        return "\n".join(lines)

    if kind == "status":
        if not pc:
            return "尚未建立主角資料。"
        enc = compute_encumbrance(pc)
        cls_str = " / ".join(f"{c['name']} Lv.{c['level']}" for c in pc.get("classes", [])) or f"Lv.{pc.get('total_level', 1)}"
        hd = pc.get("hit_dice_20", {})
        origin_die = hd.get("origin_max_die", "d8")
        growth_dice = hd.get("growth_dice", [])
        lines = [
            f"=== 【角色狀態】{pc['symbol']} {pc['name']}（{cls_str}｜XP: {pc.get('xp', 0)}） ===",
            f"HP: {pc['hp']}/{pc['hp_max']} (臨時 {pc.get('temp_hp', 0)}) [{compute_wound_tier(pc['hp'], pc['hp_max'])}]｜AC: {pc['ac']}｜速度: {pc.get('speed_ft', 30)} 呎",
            f"力竭 (2024): {pc.get('exhaustion', 0)} 層（d20 {pc.get('exhaustion', 0)*-2:+d} / 速 {pc.get('exhaustion', 0)*-5:+d} 呎）｜專注: {pc.get('concentration') or '無'}｜狀態: {', '.join(pc.get('conditions', [])) or '正常'}",
            f"負重: {enc['carried_lb']} lb / 上限 {enc['thresholds_lb']['max_carry']} lb（{enc['tier']}）{' [已棄包]' if enc['pack_dropped'] else ''}",
            f"20 槽生命骰: 出身滿骰 [{origin_die}] ＋ 成長槽 ({len(growth_dice)}/19)｜剩餘可用: {hd.get('available_count', pc.get('total_level', 1))}",
        ]
        if pc.get("resources"):
            res_parts = [f"{k}: {v.get('current', 0)}/{v.get('max', 0)}" for k, v in pc["resources"].items()]
            lines.append("職業資源: " + "｜".join(res_parts))
        return "\n".join(lines)

    if kind == "inventory":
        if not pc:
            return "尚未建立主角資料。"
        enc = compute_encumbrance(pc)
        coins = pc.get("coins", {})
        coin_str = " ".join(f"{coins.get(k, 0)} {k.upper()}" for k in ("pp", "gp", "ep", "sp", "cp"))
        attuned = [it["name"] for it in pc.get("inventory", []) if it.get("attuned")]
        lines = [
            f"=== 【背包與負重】{pc['name']} ===",
            f"錢包: {coin_str}（硬幣重 {enc['coin_weight_lb']} lb）",
            f"同調 ({len(attuned)}/{pc.get('attunement_max', 3)}): {', '.join(attuned) or '無'}",
            f"負重: {enc['carried_lb']} lb（輕載 >{enc['thresholds_lb']['encumbered']} / 重載 >{enc['thresholds_lb']['heavily_encumbered']} / 極限 {enc['thresholds_lb']['max_carry']}）→ {enc['tier']}",
        ]
        for it in pc.get("inventory", []):
            tags = []
            if it.get("equipped"):
                tags.append("裝備中")
            if it.get("attuned"):
                tags.append("已同調")
            if it.get("in_backpack"):
                tags.append("背包內")
            if it.get("stolen"):
                tags.append("贓物")
            tag_str = f" [{'/'.join(tags)}]" if tags else ""
            lines.append(f"  - {it['name']} ×{it.get('qty', 1)} ({it.get('weight_lb', 0)} lb){tag_str}")
        if pc.get("debts"):
            lines.append("【債務帳本】")
            for d in pc["debts"]:
                lines.append(f"  - 欠 {d.get('to')}: {d.get('amount_gp')} GP（{d.get('note', '')}）")
        return "\n".join(lines)

    if kind == "spells":
        if not pc:
            return "尚未建立主角資料。"
        lines = [f"=== 【法術與專注】{pc['name']} ==="]
        lines.append(f"目前專注: {pc.get('concentration') or '無'}")
        slots = pc.get("spell_slots", {})
        if slots:
            slot_str = "｜".join(f"{lv}環 {v['current']}/{v['max']}" for lv, v in sorted(slots.items(), key=lambda x: int(x[0])))
            lines.append(f"法術位: {slot_str}")
        else:
            lines.append("法術位: 無")
        known = pc.get("spells_known", [])
        if known:
            lines.append("已備／已知法術: " + "、".join(known))
        if pc.get("teleport_sigils"):
            lines.append("已抄錄傳送法陣印記: " + "、".join(pc["teleport_sigils"]))
        return "\n".join(lines)

    if kind == "party":
        if not members:
            return "目前隊伍為空。"
        lines = ["=== 【現役隊伍總覽（公開）】 ==="]
        for m in members:
            pres = "在場" if m.get("present", True) else "不在場（資訊盲區）"
            attuned_cnt = sum(1 for it in m.get("inventory", []) if it.get("attuned"))
            lines.append(
                f"  {m.get('symbol', '◆')}【{m['name']}】({m.get('role')}/{pres}) Lv.{m.get('total_level', 1)}｜"
                f"HP {m['hp']}/{m['hp_max']} ({compute_wound_tier(m['hp'], m['hp_max'])})｜AC {m['ac']}｜"
                f"同調 {attuned_cnt}/{m.get('attunement_max', 3)}｜專注: {m.get('concentration') or '無'}"
            )
        return "\n".join(lines)

    if kind == "quests":
        lines = ["=== 【任務、城邦案源與派系名望】 ==="]
        for q in quests.get("active", []):
            lines.append(f"  [進行中] {q.get('title')} — {q.get('status', '')}")
        if quests.get("leads"):
            lines.append("【當地案源／傳聞】")
            for ld in quests["leads"]:
                lines.append(f"  - ({ld.get('source', '傳聞')}) {ld.get('title')}｜賞金 {ld.get('reward_gp', '?')} GP")
        if quests.get("factions"):
            lines.append("【五大派系好感】 " + "｜".join(f"{k}: {v:+d}" for k, v in quests["factions"].items()))
        return "\n".join(lines)

    raise ValueError(f"Unknown query type: {kind}")
