# 鎖定怪物與具名 Boss 原版圖鑑（`data/monsters/`）

本目錄用於存放**鎖定數值的官方怪物、戰役模組具名 Boss（鎖死 5e 原版面板與裝備，嚴禁魔改成 5.5e 通用奧術轟擊面板）或具名骨架微調變體**的純 JSON 檔。

## 目錄與隱私隔離
- 放在 `data/monsters/*.json` 的檔案會納入公開系統（僅建議放 SRD／通用範本）。
- 放在 `data/monsters/private/*.json` 的檔案預設列入 `.gitignore`，僅存在本機戰役備課中，不隨公開發佈外洩。

## 使用方式
在開戰呼叫 `python3 tools/dnd_engine.py combat start --spec-json '...'` 時，單位只要填入 `"monster_id": "<json檔id>"`，引擎就會自動載入完整官方原版數值、裝備充能、法術位（含自動扣除戰前常駐法術位）與傳奇抗性／傳奇動作，並直接渲染出標準「開戰全明牌戰報卡」，徹底杜絕模型臨場記錯官方數據或偷放水！
