#!/usr/bin/env python3
"""Comprehensive automated test suite for the D&D 5.5e Forgotten Realms engine & read-only board server."""

from __future__ import annotations

import json
import random
import shutil
import subprocess
import sys
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS_DIR = ROOT / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import board_server
from lib.chargen import create_character, get_chargen_catalog, roll_ability_scores_4d6k3
from lib.combat import (
    calc_fall_damage,
    check_cover,
    distance_5_10_5_ft,
    end_combat,
    end_turn,
    execute_batch,
    render_ascii_grid,
    resolve_aoe,
    resolve_attack,
    resolve_death_save,
    reveal_unit,
    spend_resource,
    start_combat,
)
from lib.crafting import evaluate_custom_spell, evaluate_magic_item, evaluate_scroll, score_charge_pool
from lib.oracle import draw_sparks, oracle_ask, teleport_roll
from lib.paths import (
    CODEX_DIR,
    LOGS_DIR,
    PUBLIC_STATE_DIR,
    SECRET_STATE_DIR,
    SNAPSHOTS_DIR,
    STATE_DIR,
    load_homebrew_packs,
    load_table,
    read_json,
    read_text,
    write_json,
    write_text,
)
from lib.progression import apply_level_up, award_xp, run_long_rest
from lib.query import compute_encumbrance, run_query
from lib.state_mgr import BOOT_END_MARKER, audit_public_release, build_boot_bundle, create_snapshot, export_public_zip, init_campaign, undo_snapshot
from lib.travel import run_travel
from lib.world_time import advance_time, build_year_day_table, is_shieldmeet_year


class TestDnDEngine(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        # Back up existing state/logs/codex/snapshots so running tests NEVER overwrites real campaign data.
        cls._backup_root = ROOT / ".test_backup_tmp"
        if cls._backup_root.exists():
            shutil.rmtree(cls._backup_root)
        cls._backup_root.mkdir()
        for name, path in (("state", STATE_DIR), ("logs", LOGS_DIR), ("codex", CODEX_DIR), ("snapshots", SNAPSHOTS_DIR)):
            if path.exists():
                shutil.copytree(path, cls._backup_root / name)

    @classmethod
    def tearDownClass(cls) -> None:
        for name, path in (("state", STATE_DIR), ("logs", LOGS_DIR), ("codex", CODEX_DIR), ("snapshots", SNAPSHOTS_DIR)):
            if path.exists():
                shutil.rmtree(path)
            bkp = cls._backup_root / name
            if bkp.exists():
                shutil.copytree(bkp, path)
        shutil.rmtree(cls._backup_root, ignore_errors=True)

    def setUp(self) -> None:
        for path in (STATE_DIR, LOGS_DIR, CODEX_DIR, SNAPSHOTS_DIR):
            if path.exists():
                shutil.rmtree(path)
        init_campaign(force=True)

    def test_01_public_tables_and_harptos_shieldmeet(self) -> None:
        sparks = load_table("sparks.json")
        self.assertEqual(len(sparks["actions"]), 140)
        self.assertEqual(len(sparks["themes"]), 140)
        for tbl in ("harptos_calendar.json", "faerun_materials.json", "item_crafting.json", "npc_generator.json", "encounters.json"):
            self.assertIsInstance(load_table(tbl), dict)

        # Shieldmeet on Years 1, 5, 9...
        self.assertTrue(is_shieldmeet_year(1))
        self.assertFalse(is_shieldmeet_year(2))
        self.assertTrue(is_shieldmeet_year(5))
        self.assertEqual(len(build_year_day_table(1)), 366)
        self.assertEqual(len(build_year_day_table(2)), 365)

        # Storm extinguishes outdoor torches & 10-day advance triggers clocks/contract signals
        world = read_json(STATE_DIR / "world.json")
        world["weather"]["state"] = "storm"
        world["active_timers"] = [{"name": "松脂火把", "type": "torch", "outdoor": True, "remaining_minutes": 60}]
        res = advance_time(world, minutes=10, rng=random.Random(42))
        self.assertEqual(len(res["expired_timers"]), 1)
        res10 = advance_time(world, days=10, rng=random.Random(42))
        self.assertEqual(res10["days_crossed"], 10)
        self.assertTrue(any("幕後世界演變" in e for e in res10["events"]))
        self.assertTrue(any("每旬案源" in e for e in res10["events"]))

    def test_02_variant_encumbrance_and_drop_pack(self) -> None:
        member = {
            "abilities": {"STR": 10},
            "coins": {"gp": 500},  # 500 coins = 10 lb
            "pack_dropped": False,
            "inventory": [
                {"name": "鎧甲", "qty": 1, "weight_lb": 45.0, "in_backpack": False},
                {"name": "補給重包", "qty": 1, "weight_lb": 60.0, "in_backpack": True},
            ],
        }
        enc1 = compute_encumbrance(member)
        self.assertAlmostEqual(enc1["coin_weight_lb"], 10.0)
        self.assertAlmostEqual(enc1["carried_lb"], 115.0)
        self.assertEqual(enc1["speed_penalty_ft"], -20)
        self.assertTrue(enc1["physical_disadvantage"])

        member["pack_dropped"] = True
        enc2 = compute_encumbrance(member)
        self.assertAlmostEqual(enc2["carried_lb"], 55.0)
        self.assertEqual(enc2["speed_penalty_ft"], -10)
        self.assertFalse(enc2["physical_disadvantage"])

    def test_03_3d_5105_cover_and_fall_damage(self) -> None:
        self.assertEqual(distance_5_10_5_ft((0, 0, 0), (1, 1, 0)), 5)
        self.assertEqual(distance_5_10_5_ft((0, 0, 0), (2, 2, 0)), 15)
        self.assertEqual(distance_5_10_5_ft((0, 0, 0), (3, 3, 0)), 20)
        self.assertEqual(distance_5_10_5_ft((0, 0, 0), (2, 0, 2)), 15)
        self.assertEqual(distance_5_10_5_ft((0, 0, 0), (2, 2, 2)), 20)

        grid = {"width": 10, "height": 10, "cells": [{"x": 2, "y": 0, "cover": "full", "elevation_ft": 0, "height_ft": 10}]}
        cov_ground = check_cover(grid, (0, 0, 0), (4, 0, 0))
        self.assertTrue(cov_ground["blocked"])
        # Flying high over 10ft wall clears LOS!
        cov_high = check_cover(grid, (0, 0, 4), (4, 0, 4))
        self.assertFalse(cov_high["blocked"])

        fall = calc_fall_damage(30, rng=random.Random(7))
        self.assertTrue(3 <= fall["damage"] <= 18)
        self.assertTrue(fall["prone"])

    def test_04_combat_batch_early_stop_hidden_death_saves_and_turn_sovereignty(self) -> None:
        grid = {
            "width": 8,
            "height": 8,
            "cells": [
                {"x": 2, "y": 1, "secret_trap": "捕熊鐵夾", "trap_dc": 14, "trap_damage": "2d6", "hidden_until_detected": True},
                {"x": 4, "y": 4, "cover": "half", "elevation_ft": 0, "height_ft": 5},
            ],
        }
        units = [
            {"id": "pc", "name": "勇者", "side": "pc", "x": 1, "y": 1, "z": 0, "ac": 16, "hp": 30, "initiative": 20},
            {"id": "wiz", "name": "敵法師", "side": "enemy", "x": 3, "y": 1, "z": 0, "ac": 14, "hp": 25, "initiative": 12, "has_shield_spell": True},
        ]
        start_combat("enc_trap_test", units, grid)

        # Public combat.json must hide undetected secret trap!
        pub_before = read_json(PUBLIC_STATE_DIR / "combat.json")
        self.assertEqual(len(pub_before["grid"]["cells"]), 1)

        # Batch: move onto trap -> attack. Must Early Stop on trap and NOT execute attack!
        batch_res = execute_batch(
            [
                {"type": "move", "unit_id": "pc", "x": 2, "y": 1, "z": 0},
                {"type": "attack", "attacker_id": "pc", "target_id": "wiz", "attack_bonus": 5, "damage_expr": "1d8+3"},
            ],
            rng=random.Random(1),
        )
        self.assertTrue(batch_res["stopped_early"])
        self.assertEqual(batch_res["stop_reason"], "trap_triggered")
        self.assertEqual(len(batch_res["unexecuted_queue"]), 1)

        # Turn Ownership Iron Rule: refuse end_turn without explicit confirmation
        refused = end_turn(explicit_player_confirmed=False)
        self.assertFalse(refused["ok"])

        # AoE single shared damage roll & NO natural-20 auto-success on saves
        aoe = resolve_aoe("勇者", "火球術", "6d6", "fire", "DEX", 25, [{"id": "wiz", "save_mod": 0}], rng=random.Random(99))
        self.assertEqual(len(aoe["results"]), 1)
        self.assertFalse(aoe["results"][0]["saved"])  # even nat 20 + 0 < 25 fails in 5.5e!

        # 100% hidden death saves
        ds_pub = resolve_death_save("pc", rng=random.Random(5))
        self.assertNotIn("successes", ds_pub)
        self.assertNotIn("failures", ds_pub)
        self.assertIn("public_vital_cue", ds_pub)
        ds_secret = read_json(SECRET_STATE_DIR / "death_saves.json")
        self.assertIn("pc", ds_secret["units"])

        ascii_map = render_ascii_grid()
        self.assertIn("圖例:", ascii_map)
        end_combat()

    def test_05_progression_rest_and_hit_die_swap(self) -> None:
        # Anti-double-dip XP
        r1 = award_xp("enc_goblins", 600, highest_cr=1)
        self.assertTrue(r1["ok"])
        r2 = award_xp("enc_goblins", 600, highest_cr=1)
        self.assertFalse(r2["ok"])
        self.assertTrue(r2["already_awarded"])

        # Level-up blocked before completing Long Rest
        blocked = apply_level_up("pc_main", "戰士", 10)
        self.assertFalse(blocked["ok"])

        # Armor sleep triggers penalty (1/4 hit dice, no exhaustion drop)
        party = read_json(STATE_DIR / "party.json")
        party["members"][0]["exhaustion"] = 2
        party["members"][0]["total_level"] = 8
        party["members"][0]["hit_dice_20"]["available_count"] = 0
        write_json(STATE_DIR / "party.json", party)
        lr_pen = run_long_rest(slept_in_medium_or_heavy_armor=True, force_bypass_cooldown=True)
        self.assertEqual(lr_pen["reports"][0]["exhaustion"], 2)
        self.assertEqual(lr_pen["reports"][0]["hit_dice_available"], "2/8")

        # 24h cooldown blocks immediate second long rest
        lr_cd = run_long_rest(slept_in_medium_or_heavy_armor=False, force_bypass_cooldown=False)
        self.assertFalse(lr_cd["ok"])

        # 21+ Hit Die Swap: Lv 20 Sorcerer (d6 origin + 19x d6 growth) multiclasses Barbarian (d12)
        party = read_json(STATE_DIR / "party.json")
        pc = party["members"][0]
        pc["total_level"] = 20
        pc["hp_max"] = 100
        pc["hp"] = 100
        pc["classes"] = [{"name": "術士", "subclass": "", "level": 20, "hit_die": 6}]
        pc["hit_dice_20"] = {"origin_max_die": "d6", "growth_dice": ["d6"] * 19, "available_count": 20}
        pc["long_rest_completed_for_levelup"] = True
        write_json(STATE_DIR / "party.json", party)

        # CR < 13 gives 0 XP at Lv 20+
        xp_low = award_xp("enc_low_cr", 5000, highest_cr=10)
        self.assertEqual(xp_low["breakdown"][0]["gained_xp"], 0)

        # Multiclass Barbarian Lv 1 swaps one d6 (avg 4) -> d12 (avg 7) = +3 HP!
        lv21 = apply_level_up("pc_main", "野蠻人", 12, mode="multiclass", primary_ability_score=14, bypass_long_rest_check=True)
        self.assertTrue(lv21["ok"])
        self.assertEqual(lv21["hp_gain"], 3)
        self.assertIn("d12", lv21["hit_dice_20"]["growth_dice"])

        # Simulate reaching Barbarian Lv 20 -> swaps origin_max_die d6 (6) -> d12 (12) = +6 HP!
        party = read_json(STATE_DIR / "party.json")
        party["members"][0]["classes"][1]["level"] = 19
        write_json(STATE_DIR / "party.json", party)
        lv40 = apply_level_up("pc_main", "野蠻人", 12, mode="multiclass", primary_ability_score=14, bypass_long_rest_check=True)
        self.assertEqual(lv40["hp_gain"], 6)
        self.assertEqual(lv40["hit_dice_20"]["origin_max_die"], "d12")

    def test_06_crafting_scorer_and_custom_spell_budget(self) -> None:
        # Calibrated Overclocked Legendary item (base=92.0 with affinity-matched core vs mismatched core)
        spec = {
            "name": "通用測試星火法杖",
            "affinity_tags": ["fire", "radiant", "evocation"],
            "features": [
                {"name": "短休與黎明高環池", "type": "custom_points", "points": 28.0, "floor_rarity": "legendary"},
                {"name": "法術豁免 DC +2", "type": "anchor", "category": "spell_save_dc_attuned", "value": 2},
                {"name": "40呎免專注懸浮", "type": "anchor", "category": "passives", "value": "hover_fly_40ft_no_conc"},
                {"name": "法術攻擊 +3", "type": "anchor", "category": "spell_attack_attuned", "value": 3},
                {"name": "超新星擴張與星冕散射", "type": "custom_points", "points": 23.0, "floor_rarity": "very_rare"},
            ],
            "overclock_inputs": {
                "arcana_mod": 20,
                "monster_core_bonus": 8,
                "monster_core_affinity_tags": ["fire"],
                "legendary_forge_bonus": 4,
            },
        }
        res = evaluate_magic_item(spec)
        self.assertEqual(res["base_points"], 92.0)
        self.assertTrue(res["core_affinity_matched"])
        self.assertEqual(res["rarity"], "legendary")
        self.assertGreater(res["overclock_delta"], 0)

        # +4 weapon escalates honestly to Artifact (125+)
        art = evaluate_magic_item({"name": "破格+4劍", "features": [{"type": "anchor", "category": "weapon_unattuned", "value": 4}]})
        self.assertEqual(art["rarity"], "artifact")

        # Tier 3 flaw (fate_hunted) triggers world_clock_required and can drop escalated floor by 1 tier
        cursed = evaluate_magic_item({
            "name": "宿命之盾",
            "features": [{"type": "anchor", "category": "armor_or_shield_unattuned", "value": 3}],  # floor legendary (80 pts)
            "flaw_ids": ["fate_hunted"],
            "overclock_inputs": {"arcana_mod": 15},
        })
        self.assertTrue(cursed["world_clock_required"])
        self.assertEqual(cursed["rarity"], "very_rare")

        # Scroll 1/3 workdays exact match
        scr9 = evaluate_scroll(9)
        self.assertEqual(scr9["gp"], 50000)
        self.assertEqual(scr9["workdays_one_third"], 40)

        # 6-Dim Custom Spell Budgeter
        sp = evaluate_custom_spell({
            "name": "心靈衝擊波",
            "target_level": 3,
            "is_aoe": True,
            "damage_type": "psychic",
            "save_ability": "INT",
            "action_type": "bonus_action",
        })
        self.assertEqual(sp["recommended_honest_level"], 5)  # 3 + 2 (bonus action shift)
        self.assertEqual(sp["research_days"], 10)
        self.assertEqual(sp["research_gp"], 12500)
        self.assertEqual(sp["final_check_dc"], 20)

    def test_07_oracle_freeze_sparks_teleport_and_travel(self) -> None:
        o1 = oracle_ask("今天碼頭有開往博德之門的商船嗎？", 60, [{"label": "繁榮", "delta": 10}], freeze_key="dock_ship_d1", rng=random.Random(12))
        o2 = oracle_ask("今天碼頭有開往博德之門的商船嗎？", 60, [{"label": "繁榮", "delta": 10}], freeze_key="dock_ship_d1", rng=random.Random(999))
        self.assertTrue(o2.get("already_frozen"))
        self.assertEqual(o1["hidden_d100"], o2["hidden_d100"])

        spk = draw_sparks(mood="casual_day", scope="urban", rng=random.Random(3))
        self.assertTrue(spk["triggered"])
        self.assertIn("text", spk["action"])
        self.assertIn("text", spk["theme"])

        tp_ok = teleport_roll("permanent_circle", rng=random.Random(1))
        self.assertEqual(tp_ok["outcome"], "on_target")
        tp_false = teleport_roll("false_destination", rng=random.Random(1))
        self.assertNotEqual(tp_false["outcome"], "on_target")

        trv = run_travel("無冬城", 100.0, waystations_at_miles=[20.0], rng=random.Random(5))
        self.assertEqual(trv["interrupt"]["category"], "3_waystation_arrival")

    def test_08_boot_truncation_guard_undo_homebrew_and_board_403_isolation(self) -> None:
        # Verify boot --bundle packs companions/<id>_secret.md, relationships.json, and relations/*.md
        party = read_json(STATE_DIR / "party.json")
        party["members"].append({
            "id": "ally_torin",
            "name": "托林",
            "symbol": "◇",
            "role": "companion",
            "present": True,
            "total_level": 3,
            "hp": 28,
            "hp_max": 28,
            "ac": 16,
            "abilities": {"STR": 16, "DEX": 10, "CON": 16, "INT": 10, "WIS": 12, "CHA": 8},
            "inventory": [],
        })
        write_json(STATE_DIR / "party.json", party)
        write_text(CODEX_DIR / "companions" / "ally_torin.md", "# 托林公開誌\n愛喝酒的矮人戰士。")
        write_text(SECRET_STATE_DIR / "companions" / "ally_torin_secret.md", "# 托林秘密心理檔\nSECRET_MARKER_TORIN")
        write_json(SECRET_STATE_DIR / "relationships.json", {"pairs": {"pc_torin": {"trust": 65}}, "npc_attitudes": {}})
        write_text(SECRET_STATE_DIR / "relations" / "torin_lyra.md", "# 雙向關係卡\nPAIR_RELATION_MARKER")
        write_text(SECRET_STATE_DIR / "module" / "side_arcs" / "test_arc.md", "# 測試支線固化卡\n秘密內容")

        boot_full = build_boot_bundle(max_chars=50000)
        self.assertIn("SECRET_MARKER_TORIN", boot_full["output"])
        self.assertIn("PAIR_RELATION_MARKER", boot_full["output"])
        self.assertIn("pc_torin", boot_full["output"])
        self.assertIn("side_arcs/test_arc.md", boot_full["output"])
        self.assertIn("測試支線固化卡", boot_full["output"])
        self.assertTrue(boot_full["output"].endswith(BOOT_END_MARKER))

        # Boot bundle overflow guard + [BOOT_BUNDLE_END_OK]
        boot = build_boot_bundle(max_chars=900)
        self.assertTrue(boot["output"].endswith(BOOT_END_MARKER))
        self.assertIsNotNone(boot["overflow_file"])
        self.assertTrue((ROOT / boot["overflow_file"]).exists())

        # Undo rollback restores BOTH state/ AND logs/ cleanly
        write_text(LOGS_DIR / "combat_log.md", "# 戰鬥公開紀錄\nBEFORE_UNDO_LINE\n")
        create_snapshot("before_damage")
        party = read_json(STATE_DIR / "party.json")
        party["members"][0]["hp"] = 1
        write_json(STATE_DIR / "party.json", party)
        write_text(LOGS_DIR / "combat_log.md", "# 戰鬥公開紀錄\nAFTER_DAMAGE_LINE\n")
        undo_snapshot()
        restored = read_json(STATE_DIR / "party.json")
        self.assertEqual(restored["members"][0]["hp"], 12)
        self.assertIn("BEFORE_UNDO_LINE", read_text(LOGS_DIR / "combat_log.md"))
        self.assertNotIn("AFTER_DAMAGE_LINE", read_text(LOGS_DIR / "combat_log.md"))

        # Recursive homebrew hot-reload (loads local private pack with 0 errors if present)
        hb = load_homebrew_packs()
        self.assertEqual(hb["errors"], [])

        # Query dashboards run cleanly
        for qk in ("status", "inventory", "spells", "party", "quests", "time"):
            self.assertTrue(len(run_query(qk)) > 10)

        # Live read-only board server 403 isolation test
        srv = board_server.create_server("127.0.0.1", 0)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/") as resp:
                self.assertEqual(resp.status, 200)
                self.assertIn("5-10-5", resp.read().decode("utf-8"))

            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/state") as resp:
                self.assertEqual(resp.status, 200)
                payload = json.loads(resp.read().decode("utf-8"))
                self.assertIn("party", payload)
                self.assertIn("combat", payload)

            # Secret endpoints & traversal MUST return 403 Forbidden!
            for forbidden in (
                "/state/dm_secret/oracle_log.json",
                "/state/dm_secret/death_saves.json",
                "/api/codex?file=../state/dm_secret/dm_handoff.md",
                "/assets/../../state/dm_secret/world_clocks.json",
            ):
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(f"http://127.0.0.1:{port}{forbidden}")
                self.assertEqual(ctx.exception.code, 403)
        finally:
            srv.shutdown()
            srv.server_close()
            t.join(timeout=2)

    def test_09_cli_entrypoint_and_public_leak_audit(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(TOOLS_DIR / "dnd_engine.py"), "roll", "2d6+3"],
            capture_output=True,
            text=True,
            check=True,
        )
        out = json.loads(proc.stdout)
        self.assertTrue(5 <= out["total"] <= 15)

        audit = audit_public_release()
        self.assertTrue(audit["clean"], f"Public release leak detected: {audit['findings']}")

    def test_10_chargen_2024_system(self) -> None:
        cat = get_chargen_catalog()
        self.assertEqual(len(cat["species"]), 10)
        self.assertEqual(len(cat["classes"]), 12)
        self.assertEqual(len(cat["origin_feats"]), 10)

        rolled = roll_ability_scores_4d6k3(rng=random.Random(2024))
        self.assertEqual(len(rolled["sets"]), 6)
        for s in rolled["sets"]:
            self.assertEqual(s["total"], sum(s["kept"]))
            self.assertTrue(3 <= s["total"] <= 18)

        # Invalid 27-point-buy (too expensive) must raise ValueError
        with self.assertRaises(ValueError):
            create_character({
                "name": "超點測試",
                "species": "human",
                "background": "soldier",
                "class": "fighter",
                "stat_method": "point_buy",
                "abilities": {"STR": 15, "DEX": 15, "CON": 15, "INT": 10, "WIS": 8, "CHA": 8},  # 29 pts
            })

        # Valid 27-point-buy Dwarf Farmer (Tough) Lv 5 Paladin in Phandalin Sandbox
        pc_res = create_character({
            "name": "布林・鐵錘",
            "role": "pc",
            "species": "dwarf",
            "background": "farmer",
            "class": "paladin",
            "level": 5,
            "stat_method": "point_buy",
            "abilities": {"STR": 15, "DEX": 10, "CON": 14, "INT": 8, "WIS": 12, "CHA": 13},  # 9+2+7+0+4+5 = 27
            "background_bonuses": {"CON": 2, "STR": 1},  # farmer allows STR/CON/WIS -> CON 16 (+3), STR 16 (+3)
            "armor": "chain_mail",
            "shield": True,
            "weapons": ["warhammer"],
            "starting_location": "phandalin",
            "opening_mode": "sandbox",
            "appearance": "厚重編辮棕鬚、左肩披著舊軍毯的矮人聖武士。",
        })
        self.assertTrue(pc_res["ok"])
        m = pc_res["member"]
        # Lv1: 10 + 3(CON) + 1(Dwarf) + 2(Tough) = 16; Lv2-5: 4 * (6 + 3 + 1 + 2) = 48 -> Total 64
        self.assertEqual(m["hp_max"], 64)
        self.assertEqual(m["ac"], 18)  # Chain mail 16 + Shield 2
        self.assertEqual(m["spell_slots"]["1"]["max"], 4)
        self.assertEqual(m["spell_slots"]["2"]["max"], 2)
        self.assertEqual(len(m["hit_dice_20"]["growth_dice"]), 4)
        self.assertEqual(pc_res["opening"]["seeded_leads_count"], 3)

        # Companion creation: Human Wizard Lv 3 with 2 Origin Feats (Sage magic_initiate + Human extra alert)
        ally_res = create_character({
            "id": "ally_sera",
            "name": "瑟拉",
            "symbol": "✦",
            "role": "companion",
            "species": "human",
            "background": "sage",
            "class": "wizard",
            "level": 3,
            "stat_method": "standard_array",
            "abilities": {"STR": 8, "DEX": 14, "CON": 13, "INT": 15, "WIS": 12, "CHA": 10},
            "background_bonuses": {"INT": 2, "CON": 1},
            "origin_feats": ["alert"],
            "appearance": "袖口沾著墨水的年輕女法師。",
            "personality_hook": "對古籍執著卻極度討厭無意義冒險。",
        })
        self.assertTrue(ally_res["ok"])
        self.assertEqual(len(ally_res["member"]["origin_feats"]), 2)
        self.assertTrue((CODEX_DIR / "companions" / "ally_sera.md").exists())
        self.assertTrue((SECRET_STATE_DIR / "companions" / "ally_sera_secret.md").exists())

        # Boot bundle immediately picks up the newly scaffolded companion secret file!
        boot = build_boot_bundle(max_chars=50000)
        self.assertIn("對古籍執著卻極度討厭無意義冒險", boot["output"])

        # CLI roll-stats smoke test
        proc = subprocess.run(
            [sys.executable, str(TOOLS_DIR / "dnd_engine.py"), "chargen", "roll-stats"],
            capture_output=True,
            text=True,
            check=True,
        )
        out = json.loads(proc.stdout)
        self.assertEqual(len(out["sets"]), 6)

    def test_11_full_open_statblock_lethality_and_monster_registry(self) -> None:
        # 1. Drop temporary monster JSON in data/monsters/private/ to test monster_id auto-hydration
        mon_path = ROOT / "data" / "monsters" / "private" / "_unit_test_archmage.json"
        write_json(
            mon_path,
            {
                "id": "test_locked_archmage",
                "name": "測試大法師",
                "en_name": "Archmage",
                "cr": 12,
                "source_basis": "5e 官方原版面板鎖定",
                "ac": 15,
                "ac_source": "法師護甲",
                "hp": 99,
                "hp_max": 99,
                "dex": 14,
                "key_saves": "智 +9 / 感 +6",
                "resistances": ["法術傷害（《心智屏障》與法袍）"],
                "equipment": [{"id": "staff_power", "name": "威能法杖", "charges_max": 20}],
                "attacks": ["匕首：+6，1d4+2 穿刺"],
                "traits": ["魔法抗性（法術豁免優勢）"],
                "spellcasting": {
                    "dc": 17,
                    "attack": 9,
                    "signature_threats": ["《寒冰錐》(8d8)", "《時間停止》"],
                    "slots": {"1": 4, "8": 1, "9": 1},
                    "precast_buffs": [
                        {"name": "法師護甲", "slot_level": 1},
                        {"name": "心智屏障", "slot_level": 8},
                    ],
                },
                "legendary_resistances": 3,
                "legendary_actions": {"max": 3, "options": ["戲法 (1點)", "法杖爆發 (2點)"]},
            },
        )
        try:
            res = start_combat(
                "enc_open_card",
                [
                    {"id": "pc", "name": "愛麗絲", "side": "pc", "ac": 11, "hp": 15, "hp_max": 15, "dex": 12, "initiative": 10},
                    {"id": "boss", "monster_id": "test_locked_archmage", "side": "enemy", "initiative": 18, "x": 5, "y": 5},
                    {"id": "amb", "name": "暗影刺客", "en_name": "Assassin", "cr": 8, "source_basis": "2024 MM", "side": "enemy", "ac": 15, "hp": 78, "hidden": True, "initiative": 14},
                ],
                rng=random.Random(42),
            )
            md = res["opening_statblock_markdown"]
            # Visible boss card rendered cleanly with precast slots deducted (1st: 3/4, 8th: 0/1)!
            self.assertIn("測試大法師", md)
            self.assertIn("1環 3/4", md)
            self.assertIn("8環 0/1", md)
            self.assertIn("威能法杖（充能 20/20）", md)
            self.assertIn("傳奇抗性 (3/3 日)", md)
            self.assertIn("【法術庫權限：", md)
            # Hidden ambusher MUST NOT appear in opening card!
            self.assertNotIn("暗影刺客", md)

            # Reveal hidden ambusher immediately prints its full open statblock
            rev = reveal_unit("amb")
            self.assertTrue(rev["ok"])
            self.assertIn("暗影刺客", rev["statblock_markdown"])

            # Hard resource spending + batch spend + auto Legendary Action recharge on Boss turn
            sp1 = spend_resource("boss", "legendary_resistance", amount=1)
            self.assertTrue(sp1["ok"])
            sp2 = spend_resource("boss", "charge", key="staff_power", amount=5)
            self.assertTrue(sp2["ok"])
            sp3 = spend_resource("boss", "legendary_action", amount=2)
            self.assertTrue(sp3["ok"])
            # Reject overspending legendary actions (only 1 left!)
            sp_fail = spend_resource("boss", "legendary_action", amount=2)
            self.assertFalse(sp_fail["ok"])

            # Cycle turns back to boss -> Legendary Actions auto-recharge to 3/3!
            end_turn(True)  # -> amb
            end_turn(True)  # -> pc
            et_boss = end_turn(True)  # -> boss (Round 2)
            self.assertIn("傳奇動作回滿 (3/3)", et_boss["message"])

            # Drop-to-0 Exhaustion: PC at 15/15 takes 16 damage (overflow 1 < 15) -> +1 Exhaustion, not instant death
            atk1 = resolve_attack("boss", "pc", attack_bonus=30, damage_expr="16", damage_type="force", rng=random.Random(1))
            self.assertTrue(atk1["target_dropped"])
            self.assertFalse(atk1["instant_death"])
            self.assertTrue(atk1["exhaustion_added"])
            self.assertEqual(atk1["target_exhaustion"], 1)

            # Massive Damage Instant Death: bring PC to 10/15 then deal 30 dmg (overflow 20 >= 15) -> Instant Death!
            sec = read_json(SECRET_STATE_DIR / "combat_secret.json")
            for u in sec["units"]:
                if u["id"] == "pc":
                    u["hp"] = 10
                    u["alive"] = True
            write_json(SECRET_STATE_DIR / "combat_secret.json", sec)
            atk2 = resolve_attack("boss", "pc", attack_bonus=30, damage_expr="30", damage_type="force", rng=random.Random(1))
            self.assertTrue(atk2["instant_death"])
            end_combat()
        finally:
            if mon_path.exists():
                mon_path.unlink()

    def test_12_combat_party_sync_downed_double_tap_and_export_zip(self) -> None:
        # Start combat using actual pc_main id so combat syncs straight back to state/party.json
        start_combat(
            "enc_sync_doubletap",
            [
                {"id": "pc_main", "name": "未命名主角", "side": "pc", "x": 1, "y": 1, "z": 0, "ac": 12, "hp": 12, "hp_max": 12, "initiative": 10},
                {"id": "e_melee", "name": "冷酷刺客", "side": "enemy", "x": 1, "y": 2, "z": 0, "ac": 14, "hp": 30, "initiative": 18},
                {"id": "e_archer", "name": "弓箭手", "side": "enemy", "x": 6, "y": 6, "z": 0, "ac": 13, "hp": 20, "initiative": 15},
            ],
            rng=random.Random(7),
        )
        # 1. Drop pc_main from 12 -> 0 (14 dmg, overflow 2 < 12) => +1 exhaustion, Unconscious
        r1 = resolve_attack("e_melee", "pc_main", attack_bonus=30, damage_expr="14", damage_type="piercing", rng=random.Random(2))
        self.assertTrue(r1["target_dropped"])
        self.assertFalse(r1["instant_death"])
        self.assertEqual(r1["target_exhaustion"], 1)

        # Bug 1 check: state/party.json MUST already reflect HP=0 and exhaustion=1!
        party_mid = read_json(STATE_DIR / "party.json")
        self.assertEqual(party_mid["members"][0]["hp"], 0)
        self.assertEqual(party_mid["members"][0]["exhaustion"], 1)

        # Bug 2 check A: Melee hit within 5ft of Unconscious downed PC -> 5.5e auto-crit -> +2 hidden death save fails!
        r2 = resolve_attack("e_melee", "pc_main", attack_bonus=30, damage_expr="3", damage_type="piercing", rng=random.Random(3))
        self.assertTrue(r2["crit"])
        self.assertFalse(r2["instant_death"])
        ds_after_2 = read_json(SECRET_STATE_DIR / "death_saves.json")["units"]["pc_main"]
        self.assertEqual(ds_after_2["failures"], 2)
        self.assertEqual(ds_after_2["status"], "dying")

        # Bug 2 check B: Ranged non-crit hit on downed PC -> +1 failure -> 3/3 failures -> DEAD!
        r3 = resolve_attack("e_archer", "pc_main", attack_bonus=30, damage_expr="4", damage_type="piercing", rng=random.Random(4))
        self.assertTrue(r3["instant_death"])
        ds_after_3 = read_json(SECRET_STATE_DIR / "death_saves.json")["units"]["pc_main"]
        self.assertGreaterEqual(ds_after_3["failures"], 3)
        self.assertEqual(ds_after_3["status"], "dead")

        # Bug 1 check after end_combat(): HP=0, exhaustion=1, alive=False MUST persist in party.json & party_public.json!
        end_combat()
        party_end = read_json(STATE_DIR / "party.json")
        self.assertEqual(party_end["members"][0]["hp"], 0)
        self.assertEqual(party_end["members"][0]["exhaustion"], 1)
        self.assertFalse(party_end["members"][0]["alive"])
        pub_end = read_json(PUBLIC_STATE_DIR / "party_public.json")
        self.assertEqual(pub_end["members"][0]["hp"], 0)
        self.assertEqual(pub_end["members"][0]["exhaustion"], 1)

        # 3. Clean public release zip packager excludes all private/save files
        tmp_zip = ROOT / ".test_backup_tmp" / "public_release_check.zip"
        exp = export_public_zip(tmp_zip)
        self.assertTrue(exp["ok"], f"Export failed: {exp}")
        with zipfile.ZipFile(tmp_zip, "r") as zf:
            names = zf.namelist()
            self.assertIn("dnd_rp/GEMINI.md", names)
            self.assertIn("dnd_rp/tools/dnd_engine.py", names)
            for forbidden_prefix in (
                "dnd_rp/state/",
                "dnd_rp/snapshots/",
                "dnd_rp/logs/",
                "dnd_rp/codex/",
                "dnd_rp/data/homebrew/private/",
                "dnd_rp/data/monsters/private/",
                "dnd_rp/docs/design_roadmap.md",
            ):
                self.assertFalse(
                    any(n.startswith(forbidden_prefix) for n in names),
                    f"Forbidden private path leaked into public zip: {forbidden_prefix}",
                )


if __name__ == "__main__":
    unittest.main(verbosity=2)
