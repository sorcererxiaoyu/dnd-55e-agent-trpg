# D&D 5.5e (2024) 費倫奇幻文字跑團系統（Portable CLI + Local Browser Tactical HUD）

一套**純文字、零第三方依賴、純相對路徑可攜**的 **D&D 5.5e（2024 版）被遺忘的國度（Forgotten Realms）** AI 跑團規則引擎與雙視窗即時戰術面板。

專為「**高注意力訊噪比、防長對話 OOC、真隨機透明算式、零劇透物理隔離、極致節省每日呼叫次數**」所設計，只需 Python 3 與任意支援 CLI / 工具呼叫的 AI 代理即可直接開團。

---

## 核心特色

- **純 Python 3 標準庫 ＋ 零外部依賴**：無須 `pip install`、無外部 CDN，整個資料夾打包帶著走即可在任何 macOS / Linux / Windows 上啟動。
- **單次打包啟動（`boot --bundle`）與無縫跨對話交接**：
  - 開新對話或切換帳號時，1 次指令打包核心狀態、風格檔、雙交接簡報、現役隊友誌與世界時鐘（內建字數防截斷安全閥與 `[BOOT_BUNDLE_END_OK]` 尾標）。
  - 隨時輸入 **`準備交接`** 建立封存與命名快照，支援長期戰役跨數十場對話零失憶接力。
- **雙視窗唯讀即時戰術面板（`tools/board_server.py` + `web/index.html`）**：
  - 僅監聽 `127.0.0.1`，伺服器程式碼層**物理隔離 `state/dm_secret/`（回傳 HTTP 403）**，絕不洩露暗骰、隱藏陷阱、未鑑定詛咒或 NPC 機密心理。
  - 0.5 秒自動同步：彩色真 Z 軸戰棋盤、滑鼠點選 `5-10-5` 立體測距尺、高度徽章、戰爭迷霧、先攻條、敵我精確 HP ＋ 傷勢分級、20 槽生命骰視覺面板、變體負重條、公開 Codex 與 Combat Log；無瀏覽器環境提供純半形雙字元 ASCII 網格備援。
- **硬核 5.5e 規則與防偷懶演算**：
  - 公開戰鬥全實骰禁用均值、反動態縮放與 5e 具名 Boss 原版面板鎖定（支援 `data/monsters/` 本地鎖定圖鑑）、開戰自動輸出全明牌戰報卡並預扣戰前常駐法術位、傳奇抗性／傳奇動作每輪重置與裝備充能硬碟實扣、溢傷即死＋歸零倒地疊 1 層 2024 力竭、AOE 單次傷害骰、豁免無自然 20 自動成功、2024 全部 8 種武器精通、真 Z 軸遮蔽與摔落、`batch` 複合指令內建**條件急停（Early Stop）**死守主角回合主權。
  - **100% 幕後暗骰**：死亡豁免（前台只給呼吸失血徵兆）、7 環《傳送術》D100、客觀因子世界神諭（立即固化防洗骰）與 140×140 三池動態加權費倫火花表。
  - **哈普托斯雙軌時間制**：12 月 30 天制＋5 節日＋盾會日閏年、前台六時段＋後台火把／法術精準倒數、平滑季節天氣連動、5～7 天幕後勢力時鐘與每旬劍灣案源新陳代謝。
  - **深度養成與製作**：5.5e 變體階梯負重（5×/10×/15×、50 硬幣＝1 磅、開戰棄包）、硬核紮營與穿甲懲罰、21+ 級 20 槽 Hit Die Swap、百分制非線性魔裝計分器（含同調壓縮稅、親和核心超頻、三階真痛代價詛咒、`1/3` 工時）與六維積木式自創法術預算器。
- **完整 D&D 2024（5.5e）對話創角系統（`chargen`）**：內建 2024 版 10 大物種、16 種背景（含自由拼裝 `custom`、`+2/+1` 或 `+1/+1/+1` 屬性加值與起源專長）、12 大職業（自動掛載 `data/homebrew/` 自製子職）、標準數列／27 購點／引擎實骰 `4d6k3`／自訂屬性、Lv 1～20 固定平骰血量與 20 槽生命骰精算、同行隊友四件套腳手架，以及三路徑開局（費倫日常沙盒自動注入首批案源／官方模組／自訂開場）。
- **模組化自製內容熱載入（公開／私人隔離）**：
  - 放入 `data/homebrew/`（或列入 `.gitignore` 的 `data/homebrew/private/`）即可透過 **`重讀設定`** 零改碼熱載入自製子職、法術、魔裝與伴生坐騎。

---

## 快速開始（Quick Start）

### 1. 初始化純淨戰役存檔
```bash
python3 tools/dnd_engine.py init
```

### 2. （選配）啟動右視窗本機即時戰術與狀態面板
```bash
python3 tools/board_server.py --port 8765
# 瀏覽器開啟 http://127.0.0.1:8765/
```

### 3. 開啟前台 DM 對話開始跑團
在你的 AI CLI／代理中將工作目錄設為本專案根目錄（自動讀取 `GEMINI.md`），輸入：
- `請執行 boot --bundle 並展開 Session 0 創角`（新團開局）
- 或 `請執行 boot --bundle 接續進度`（跨對話接力）

### 4. 驗證系統測試與公開防洩漏掃描
```bash
python3 tests/test_engine.py
python3 tools/dnd_engine.py audit-public
```

---

## 目錄結構

```text
dnd_rp/
├── GEMINI.md                     # 前台 DM 最高行為鐵律與 CLI 速查
├── README.md                     # 專案說明（本檔）
├── docs/                         # 完整規則與架構規格書
│   ├── style_profile.md          # 正向文風規範與尺度開關（可自訂）
│   ├── confirmed_blueprint.md    # 系統架構總覽
│   ├── npc_spec.md               # 自主隊友與防 OOC 四道防線
│   ├── memory_and_handoff_spec.md
│   ├── module_and_oracle_spec.md
│   ├── world_time_and_simulation_spec.md
│   ├── travel_and_transport_spec.md
│   ├── combat_and_tactical_spec.md
│   ├── death_and_emergent_spec.md
│   ├── party_logistics_and_crime_spec.md
│   └── progression_and_crafting_spec.md
├── data/
│   ├── tables/                   # 哈普托斯曆、140×140 火花表、特種材料、魔裝與法術公式表、遭遇與 NPC 產生表
│   └── homebrew/                 # 自製子職／法術／魔裝／伴生熱載入區（private/ 預設 .gitignore）
├── templates/                    # 隊友公開／秘密卡、NPC 卡與雙向關係卡範本
├── tools/
│   ├── dnd_engine.py             # 規則引擎統一 CLI 入口
│   ├── board_server.py           # 127.0.0.1 唯讀戰術面板伺服器（403 隔離 dm_secret）
│   └── lib/                      # 模組化純標準庫實作
├── web/
│   └── index.html                # 單檔零依賴離線戰術棋盤與狀態 HUD
└── tests/
    └── test_engine.py            # 全系統自動化單元測試
```

*(註：`state/`、`codex/`、`logs/`、`snapshots/` 與 `data/homebrew/private/` 均已列入 `.gitignore`，只存在於你的本機戰役中。)*

---

## 常用 CLI 指令一覽

| 指令 | 用途 |
| :--- | :--- |
| `python3 tools/dnd_engine.py init` | 建立乾淨初始存檔與目錄 |
| `python3 tools/dnd_engine.py chargen <catalog\|roll-stats\|create>` | D&D 2024 創角查表、實骰 4d6k3 與單次驗算建角／建隊友 |
| `python3 tools/dnd_engine.py boot --bundle` | 單次打包載入開團所需全部熱記憶（附截斷防護） |
| `python3 tools/dnd_engine.py reload` | 熱重載並校驗 `data/homebrew/` 與風格檔 |
| `python3 tools/dnd_engine.py query <status\|inventory\|spells\|party\|quests\|time>` | 唯讀快捷查詢（0 劇情推進） |
| `python3 tools/dnd_engine.py roll "2d8+4" [--adv\|--dis\|--crit\|--max]` | 真隨機擲骰與透明算式 |
| `python3 tools/dnd_engine.py combat <start\|move\|attack\|death-save\|end-turn\|end\|ascii\|dist\|fall>` | 5.5e 戰鬥、真 Z 軸與暗骰死亡豁免 |
| `python3 tools/dnd_engine.py batch --actions-json '[...]'` | 單次複合行動結算（內建條件急停 Early Stop） |
| `python3 tools/dnd_engine.py time advance --periods 1` | 雙軌哈普托斯推進、天氣與世界時鐘 |
| `python3 tools/dnd_engine.py rest <short\|long>` | 硬核短休／長休結算 |
| `python3 tools/dnd_engine.py travel --to "無冬城" --miles 100` | 逐日長途旅行模擬與 6 類急停 |
| `python3 tools/dnd_engine.py oracle <ask\|spark\|reroll-spark\|teleport>` | 100% 幕後暗投神諭、三池火花與傳送術 D100 |
| `python3 tools/dnd_engine.py craft <item\|spell\|scroll>` | 魔裝百分制計分、自創法術預算與卷軸查詢 |
| `python3 tools/dnd_engine.py checkpoint --public "..." --dm "..."` | 滾動存檔與快照 |
| `python3 tools/dnd_engine.py handoff --label ch1` | 封存跨對話交接命名快照 |
| `python3 tools/dnd_engine.py undo [--list\|--to ID]` | 隨時回滾至先前快照（自動留還原點） |
| `python3 tools/dnd_engine.py search <關鍵字>` | 0 模型呼叫本機全文檢索 |
| `python3 tools/dnd_engine.py audit-public` | 公開發佈前防私人內容外洩掃描 |
| `python3 tools/dnd_engine.py export-public --out ../dnd_rp_public.zip` | 通過防洩漏掃描後一鍵打包純淨公開版 `.zip`（不動本機存檔） |
