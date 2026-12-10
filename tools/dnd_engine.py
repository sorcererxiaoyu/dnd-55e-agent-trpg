#!/usr/bin/env python3
"""D&D 5.5e Forgotten Realms Rule Engine CLI (pure Python 3 stdlib, relative paths only)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# Ensure sibling lib/ is importable regardless of current working directory.
TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from lib.chargen import create_character, get_chargen_catalog, roll_ability_scores_4d6k3
from lib.combat import (
    calc_fall_damage,
    distance_5_10_5_ft,
    end_combat,
    end_turn,
    execute_batch,
    move_unit,
    render_ascii_grid,
    resolve_aoe,
    resolve_attack,
    resolve_death_save,
    reveal_unit,
    spend_resource,
    start_combat,
)
from lib.crafting import evaluate_custom_spell, evaluate_magic_item, evaluate_scroll
from lib.dice import roll_d20, roll_expr
from lib.oracle import draw_sparks, oracle_ask, reroll_spark_word, teleport_roll
from lib.paths import STATE_DIR, load_homebrew_packs, read_json, write_json
from lib.progression import apply_level_up, award_xp, run_long_rest, run_short_rest
from lib.query import run_query, sync_public_party
from lib.state_mgr import (
    DEFAULT_MAX_BOOT_CHARS,
    audit_public_release,
    build_boot_bundle,
    create_snapshot,
    export_public_zip,
    init_campaign,
    list_snapshots,
    save_checkpoint,
    search_records,
    undo_snapshot,
)
from lib.travel import run_travel
from lib.world_time import advance_time, days_since, format_date_header


def _print_json(data: object) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="dnd_engine.py", description="D&D 5.5e 費倫跑團規則引擎")
    sub = parser.add_subparsers(dest="cmd", required=True)

    # init
    p_init = sub.add_parser("init", help="初始化純淨空戰役存檔與目錄")
    p_init.add_argument("--force", action="store_true", help="覆寫既有檔案")

    # chargen (D&D 2024 5.5e Session 0 character & companion creation)
    p_cg = sub.add_parser("chargen", help="D&D 2024 (5.5e) 創角與隊友建檔系統（支援標準數列／27購點／4d6去最小／自訂）")
    cg_sub = p_cg.add_subparsers(dest="cg_cmd", required=True)
    cg_sub.add_parser("catalog", help="檢視 2024 物種、背景、起源專長、12 職業、出發地與自製子職目錄")
    cg_sub.add_parser("roll-stats", help="引擎真隨機公開實骰 6 組 4d6 去最小")
    p_cg_create = cg_sub.add_parser("create", help="單次呼叫校驗並建立合法 2024 主角或隊友")
    p_cg_create.add_argument("--spec-json", required=True, help="角色規格 JSON 字串或檔案路徑")

    # boot
    p_boot = sub.add_parser("boot", help="單次打包啟動簡報（附防截斷安全閥與尾標）")
    p_boot.add_argument("--bundle", action="store_true", default=True, help="輸出打包啟動包")
    p_boot.add_argument("--max-chars", type=int, default=DEFAULT_MAX_BOOT_CHARS, help="stdout 安全字數上限")

    # reload
    sub.add_parser("reload", help="熱重載 data/homebrew/ 與風格檔並驗證合法性")

    # checkpoint & handoff
    p_chk = sub.add_parser("checkpoint", help="滾動存檔並寫入交接摘要與自動快照")
    p_chk.add_argument("--public", default="", help="公開進度備註")
    p_chk.add_argument("--dm", default="", help="DM 機密備註")
    p_chk.add_argument("--label", default="checkpoint", help="快照標籤")

    p_ho = sub.add_parser("handoff", help="手動封存交接（準備交接）")
    p_ho.add_argument("--label", default="handoff", help="命名快照標籤")
    p_ho.add_argument("--public", default="", help="公開交接簡報補充")
    p_ho.add_argument("--dm", default="", help="DM 機密交接簡報補充")

    # undo
    p_undo = sub.add_parser("undo", help="隨時回滾至上一快照（或列出／指定快照）")
    p_undo.add_argument("--list", action="store_true", help="列出全部可用快照")
    p_undo.add_argument("--to", default=None, help="指定還原之快照 ID")

    # query
    p_q = sub.add_parser("query", help="唯讀快捷面板（0 劇情推進）")
    p_q.add_argument("kind", choices=["status", "inventory", "spells", "party", "quests", "time"])

    # roll
    p_roll = sub.add_parser("roll", help="純真隨機擲骰並輸出完整透明算式")
    p_roll.add_argument("expr", help="骰子算式（例：1d20+7、2d8+4、d100）")
    p_roll.add_argument("--adv", action="store_true", help="d20 優勢")
    p_roll.add_argument("--dis", action="store_true", help="d20 劣勢")
    p_roll.add_argument("--crit", action="store_true", help="傷害骰重擊翻倍")
    p_roll.add_argument("--max", action="store_true", help="傷害骰取理論極大值")

    # time
    p_time = sub.add_parser("time", help="哈普托斯雙軌時間、計時器與日期差查詢")
    time_sub = p_time.add_subparsers(dest="time_cmd", required=True)
    p_tadv = time_sub.add_parser("advance", help="推進時間、天氣、火把倒數與世界時鐘")
    p_tadv.add_argument("--periods", type=int, default=0)
    p_tadv.add_argument("--minutes", type=int, default=0)
    p_tadv.add_argument("--days", type=int, default=0)
    p_tadv.add_argument("--minor-actions", type=int, default=0)
    p_tsince = time_sub.add_parser("since", help="精算距今真實天數（防時間穿幫）")
    p_tsince.add_argument("past_day", type=int)

    # rest
    p_rest = sub.add_parser("rest", help="硬核短休／長休結算")
    p_rest.add_argument("kind", choices=["short", "long"])
    p_rest.add_argument("--armor-sleep", action="store_true", help="硬穿中／重甲睡覺（觸發懲罰）")
    p_rest.add_argument("--force-cooldown", action="store_true", help="略過 24 小時冷卻檢查")

    # levelup & xp
    p_xp = sub.add_parser("xp", help="5.5e 均分 XP（防 encounter_id 重複刷取）")
    p_xp.add_argument("--encounter-id", required=True)
    p_xp.add_argument("--total", type=int, required=True)
    p_xp.add_argument("--max-cr", type=float, default=1.0)

    p_lv = sub.add_parser("levelup", help="固定平骰升級與 21+ 級 20 槽 Hit Die Swap")
    p_lv.add_argument("--member", required=True)
    p_lv.add_argument("--class-name", required=True)
    p_lv.add_argument("--hit-die", type=int, choices=[6, 8, 10, 12], required=True)
    p_lv.add_argument("--mode", choices=["standard", "epic_boon", "multiclass"], default="standard")
    p_lv.add_argument("--boon-name", default="")
    p_lv.add_argument("--primary-ability", type=int, default=13)
    p_lv.add_argument("--tough", action="store_true")
    p_lv.add_argument("--bypass-rest", action="store_true")

    # combat
    p_cbt = sub.add_parser("combat", help="5.5e 戰鬥、真 Z 軸、暗骰死亡豁免與 ASCII 棋盤")
    cbt_sub = p_cbt.add_subparsers(dest="cbt_cmd", required=True)
    p_cstart = cbt_sub.add_parser("start", help="以 JSON 規格開戰並自動擲 2024 先攻")
    p_cstart.add_argument("--spec-json", required=True, help="含 encounter_id, units, grid 之 JSON 字串或檔案路徑")
    p_cmove = cbt_sub.add_parser("move", help="單位 3D 移動")
    p_cmove.add_argument("--unit", required=True)
    p_cmove.add_argument("--x", type=int, required=True)
    p_cmove.add_argument("--y", type=int, required=True)
    p_cmove.add_argument("--z", type=int, default=0)
    p_cmove.add_argument("--teleport", action="store_true")
    p_catk = cbt_sub.add_parser("attack", help="結算單次攻擊（含遮蔽、智慧反應、專注、武器精通）")
    p_catk.add_argument("--attacker", required=True)
    p_catk.add_argument("--target", required=True)
    p_catk.add_argument("--bonus", type=int, required=True)
    p_catk.add_argument("--damage", required=True)
    p_catk.add_argument("--type", default="slashing")
    p_catk.add_argument("--adv", action="store_true")
    p_catk.add_argument("--dis", action="store_true")
    p_catk.add_argument("--crit-min", type=int, default=20)
    p_catk.add_argument("--mastery", default=None)
    p_catk.add_argument("--graze-mod", type=int, default=0)
    p_catk.add_argument("--maximize", action="store_true")
    p_catk.add_argument("--vuln", action="store_true")
    p_catk.add_argument("--resist", action="store_true")
    p_catk.add_argument("--immune", action="store_true")
    p_catk.add_argument("--check-cover", action="store_true")
    p_cds = cbt_sub.add_parser("death-save", help="100%% 幕後暗骰死亡豁免")
    p_cds.add_argument("--unit", required=True)
    p_crev = cbt_sub.add_parser("reveal", help="隱匿伏兵／增援現身並立即補印完整明牌卡")
    p_crev.add_argument("--unit", required=True)
    p_csp = cbt_sub.add_parser("spend", help="實扣單位傳奇抗性／傳奇動作／法術位／裝備充能")
    p_csp.add_argument("--unit", required=True)
    p_csp.add_argument("--type", dest="res_type", choices=["legendary_resistance", "legendary_action", "spell_slot", "charge"], required=True)
    p_csp.add_argument("--key", default="")
    p_csp.add_argument("--amount", type=int, default=1)
    p_cendt = cbt_sub.add_parser("end-turn", help="僅在玩家宣告「結束回合」時切換下一順位")
    p_cendt.add_argument("--confirmed", action="store_true", default=True)
    cbt_sub.add_parser("end", help="結束當前戰鬥")
    cbt_sub.add_parser("ascii", help="輸出純半形雙字元 ASCII 備援棋盤")
    p_cdist = cbt_sub.add_parser("dist", help="計算 3D 5-10-5 距離（格座標）")
    p_cdist.add_argument("coords", nargs=6, type=int, metavar=("X1", "Y1", "Z1", "X2", "Y2", "Z2"))
    p_cfall = cbt_sub.add_parser("fall", help="計算摔落傷害（每 10 呎 1d6）")
    p_cfall.add_argument("drop_ft", type=int)

    # batch
    p_batch = sub.add_parser("batch", help="單次複合指令執行（內建條件急停 Early Stop）")
    p_batch.add_argument("--actions-json", required=True, help="動作陣列 JSON 字串或檔案路徑")

    # travel
    p_trv = sub.add_parser("travel", help="1.3 逐日長途旅行迴圈與 6 類自動急停")
    p_trv.add_argument("--to", required=True)
    p_trv.add_argument("--miles", type=float, required=True)
    p_trv.add_argument("--pace", choices=["slow", "normal", "fast"], default="normal")
    p_trv.add_argument("--terrain", default="road_trade")
    p_trv.add_argument("--hours", type=int, default=8)
    p_trv.add_argument("--waystations", default="", help="逗號分隔中途驛站哩程，例：25,60")
    p_trv.add_argument("--mount-kmh", type=float, default=None, help="特殊飛行／奇點坐騎巡航時速")

    # oracle
    p_orc = sub.add_parser("oracle", help="100%% 暗投客觀世界神諭、三池火花表與傳送術 D100")
    orc_sub = p_orc.add_subparsers(dest="orc_cmd", required=True)
    p_oask = orc_sub.add_parser("ask", help="客觀因子暗投世界神諭（立即固化防洗骰）")
    p_oask.add_argument("--question", required=True)
    p_oask.add_argument("--base", type=int, required=True)
    p_oask.add_argument("--mods-json", default="[]")
    p_oask.add_argument("--key", default=None)
    p_ospk = orc_sub.add_parser("spark", help="抽取三池費倫雙詞火花")
    p_ospk.add_argument("--mood", choices=["casual_day", "eerie_night_dungeon", "serious_tragedy"], default="casual_day")
    p_ospk.add_argument("--scope", choices=["any", "urban", "wilderness", "dungeon", "sea"], default="any")
    p_ospk.add_argument("--check-twist", action="store_true")
    p_orer = orc_sub.add_parser("reroll-spark", help="紀錄式重抽單一火花詞（限 1 次）")
    p_orer.add_argument("--field", choices=["action", "theme"], required=True)
    p_orer.add_argument("--mood", default="casual_day")
    p_orer.add_argument("--scope", default="any")
    p_otel = orc_sub.add_parser("teleport", help="7 環傳送術 100%% 幕後暗投 D100")
    p_otel.add_argument("--familiarity", required=True)
    p_otel.add_argument("--miles", type=float, default=100.0)

    # craft
    p_crf = sub.add_parser("craft", help="4.2 魔裝百分制計分器、卷軸與六維自創法術預算器")
    crf_sub = p_crf.add_subparsers(dest="crf_cmd", required=True)
    p_citem = crf_sub.add_parser("item", help="計算魔裝百分制分數、超頻、詛咒、金幣與 1/3 工時")
    p_citem.add_argument("--spec-json", required=True)
    p_cspell = crf_sub.add_parser("spell", help="計算自創法術六維預算、誠實環階與研發成本")
    p_cspell.add_argument("--spec-json", required=True)
    p_cscr = crf_sub.add_parser("scroll", help="查詢 1/3 工時法術卷軸費用與天數")
    p_cscr.add_argument("level", type=int)

    # search
    p_srch = sub.add_parser("search", help="0 模型呼叫本機全文檢索（logs/codex/docs/state）")
    p_srch.add_argument("keyword")
    p_srch.add_argument("--public-only", action="store_true")
    p_srch.add_argument("--max-hits", type=int, default=25)

    # audit-public & export-public
    p_aud = sub.add_parser("audit-public", help="公開發佈前防私人內容外洩自動掃描")
    p_aud.add_argument("--terms", default="", help="額外指定檢查詞彙（逗號分隔）")
    p_exp = sub.add_parser("export-public", help="通過防洩漏掃描後一鍵打包純淨公開版 .zip（不動本地存檔）")
    p_exp.add_argument("--out", required=True, help="輸出壓縮檔路徑（例：../dnd_rp_public.zip）")

    args = parser.parse_args(argv)

    def _load_json_arg(raw: str) -> object:
        p = Path(raw)
        if p.exists() and p.is_file():
            return read_json(p)
        return json.loads(raw)

    if args.cmd == "init":
        _print_json(init_campaign(force=args.force))
    elif args.cmd == "chargen":
        if args.cg_cmd == "catalog":
            _print_json(get_chargen_catalog())
        elif args.cg_cmd == "roll-stats":
            _print_json(roll_ability_scores_4d6k3())
        elif args.cg_cmd == "create":
            spec = _load_json_arg(args.spec_json)
            assert isinstance(spec, dict)
            _print_json(create_character(spec))
    elif args.cmd == "boot":
        res = build_boot_bundle(max_chars=args.max_chars)
        print(res["output"])
    elif args.cmd == "reload":
        hb = load_homebrew_packs()
        _print_json({
            "status": "ok" if not hb["errors"] else "errors_found",
            "counts": {k: len(hb[k]) for k in ("subclasses", "spells", "items", "companions")},
            "loaded_files": hb["loaded_files"],
            "errors": hb["errors"],
        })
    elif args.cmd == "checkpoint":
        _print_json(save_checkpoint(public_note=args.public, dm_note=args.dm, label=args.label))
    elif args.cmd == "handoff":
        _print_json(save_checkpoint(public_note=args.public, dm_note=args.dm, label=f"handoff_{args.label}"))
    elif args.cmd == "undo":
        if args.list:
            _print_json({"snapshots": list_snapshots()})
        else:
            _print_json(undo_snapshot(args.to))
    elif args.cmd == "query":
        print(run_query(args.kind))
    elif args.cmd == "roll":
        if args.adv or args.dis:
            # Parse optional +mod from e.g. 1d20+5
            mod = 0
            if "+" in args.expr:
                mod = int(args.expr.split("+", 1)[1])
            elif "-" in args.expr:
                mod = -int(args.expr.split("-", 1)[1])
            _print_json(roll_d20(mod, advantage=args.adv, disadvantage=args.dis))
        else:
            _print_json(roll_expr(args.expr, crit=args.crit, maximize=args.max))
    elif args.cmd == "time":
        world = read_json(STATE_DIR / "world.json")
        if args.time_cmd == "advance":
            create_snapshot("auto")
            res = advance_time(world, periods=args.periods, minutes=args.minutes, days=args.days, minor_actions=args.minor_actions)
            write_json(STATE_DIR / "world.json", world)
            sync_public_party(world=world)
            _print_json(res)
        elif args.time_cmd == "since":
            diff = days_since(world, args.past_day)
            _print_json({"current_campaign_day": world["time"]["campaign_day"], "past_day": args.past_day, "days_ago": diff})
    elif args.cmd == "rest":
        create_snapshot("auto")
        if args.kind == "short":
            _print_json(run_short_rest())
        else:
            _print_json(run_long_rest(slept_in_medium_or_heavy_armor=args.armor_sleep, force_bypass_cooldown=args.force_cooldown))
    elif args.cmd == "xp":
        create_snapshot("auto")
        _print_json(award_xp(args.encounter_id, args.total, args.max_cr))
    elif args.cmd == "levelup":
        create_snapshot("auto")
        _print_json(
            apply_level_up(
                args.member,
                args.class_name,
                args.hit_die,
                mode=args.mode,
                boon_name=args.boon_name,
                primary_ability_score=args.primary_ability,
                has_tough_feat=args.tough,
                bypass_long_rest_check=args.bypass_rest,
            )
        )
    elif args.cmd == "combat":
        if args.cbt_cmd == "start":
            create_snapshot("auto")
            spec = _load_json_arg(args.spec_json)
            assert isinstance(spec, dict)
            _print_json(start_combat(spec.get("encounter_id", "enc_1"), spec.get("units", []), spec.get("grid")))
        elif args.cbt_cmd == "move":
            create_snapshot("auto")
            _print_json(move_unit(args.unit, args.x, args.y, args.z, teleport=args.teleport))
        elif args.cbt_cmd == "attack":
            create_snapshot("auto")
            _print_json(
                resolve_attack(
                    args.attacker,
                    args.target,
                    args.bonus,
                    args.damage,
                    args.type,
                    advantage=args.adv,
                    disadvantage=args.dis,
                    crit_min=args.crit_min,
                    mastery=args.mastery,
                    ability_mod_for_graze=args.graze_mod,
                    maximize=args.maximize,
                    vulnerability=args.vuln,
                    resistance=args.resist,
                    immunity=args.immune,
                    ranged_check_cover=args.check_cover,
                )
            )
        elif args.cbt_cmd == "death-save":
            _print_json(resolve_death_save(args.unit))
        elif args.cbt_cmd == "reveal":
            create_snapshot("auto")
            _print_json(reveal_unit(args.unit))
        elif args.cbt_cmd == "spend":
            create_snapshot("auto")
            _print_json(spend_resource(args.unit, args.res_type, args.key, args.amount))
        elif args.cbt_cmd == "end-turn":
            create_snapshot("auto")
            _print_json(end_turn(explicit_player_confirmed=args.confirmed))
        elif args.cbt_cmd == "end":
            create_snapshot("auto")
            _print_json(end_combat())
        elif args.cbt_cmd == "ascii":
            print(render_ascii_grid())
        elif args.cbt_cmd == "dist":
            c = args.coords
            _print_json({"distance_ft": distance_5_10_5_ft((c[0], c[1], c[2]), (c[3], c[4], c[5]))})
        elif args.cbt_cmd == "fall":
            _print_json(calc_fall_damage(args.drop_ft))
    elif args.cmd == "batch":
        create_snapshot("auto")
        actions = _load_json_arg(args.actions_json)
        assert isinstance(actions, list)
        _print_json(execute_batch(actions))
    elif args.cmd == "travel":
        create_snapshot("auto")
        ws = [float(x.strip()) for x in args.waystations.split(",") if x.strip()]
        _print_json(
            run_travel(
                args.to,
                args.miles,
                pace=args.pace,
                terrain=args.terrain,
                hours_per_day=args.hours,
                waystations_at_miles=ws,
                special_mount_cruise_kmh=args.mount_kmh,
            )
        )
    elif args.cmd == "oracle":
        if args.orc_cmd == "ask":
            mods = json.loads(args.mods_json)
            _print_json(oracle_ask(args.question, args.base, mods, freeze_key=args.key))
        elif args.orc_cmd == "spark":
            _print_json(draw_sparks(mood=args.mood, scope=args.scope, check_daily_twist=args.check_twist))
        elif args.orc_cmd == "reroll-spark":
            _print_json(reroll_spark_word(args.field, mood=args.mood, scope=args.scope))
        elif args.orc_cmd == "teleport":
            _print_json(teleport_roll(args.familiarity, args.miles))
    elif args.cmd == "craft":
        if args.crf_cmd == "item":
            spec = _load_json_arg(args.spec_json)
            assert isinstance(spec, dict)
            _print_json(evaluate_magic_item(spec))
        elif args.crf_cmd == "spell":
            spec = _load_json_arg(args.spec_json)
            assert isinstance(spec, dict)
            _print_json(evaluate_custom_spell(spec))
        elif args.crf_cmd == "scroll":
            _print_json(evaluate_scroll(args.level))
    elif args.cmd == "search":
        _print_json({"keyword": args.keyword, "hits": search_records(args.keyword, public_only=args.public_only, max_hits=args.max_hits)})
    elif args.cmd == "audit-public":
        extra = [t.strip() for t in args.terms.split(",") if t.strip()]
        _print_json(audit_public_release(extra or None))
    elif args.cmd == "export-public":
        _print_json(export_public_zip(args.out))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
