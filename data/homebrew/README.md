# 自製內容熱載入包（Homebrew Packs）

本目錄支援 **零改碼熱載入（Hot-Reload）** 任何自製子職、法術、魔法物品與伴生／特殊坐騎。

## 目錄結構

- `subclasses/` — 公開或通用自製子職（`.json`）
- `spells/` — 公開或通用自製法術集（`.json`）
- `items/` — 公開或通用自製裝備／魔法物品（`.json`）
- `companions/` — 公開或通用特殊伴生生物／專屬坐騎（`.json`）
- `private/` — **本機私人戰役包（預設列入 `.gitignore`）**。引擎啟動時會自動遞迴掃描 `data/homebrew/`（包含本機存在的 `private/` 子目錄），若不存在則靜默跳過；另可於 `private/audit_terms.txt`（每行一個關鍵字）填入私人角色／地名，執行 `dnd_engine.py audit-public` 時會自動一併掃描，確保公開發佈絕不外洩私人設定。

## 熱載入方式

1. 將合法的 `.json` 檔案放入對應分類目錄（或 `private/` 內對應分類）。
2. 在前台 DM 對話輸入 **`重讀設定`**（或下次啟動執行 `dnd_engine.py boot --bundle`），引擎即重新掃描並掛載最新特性與鉤子（Hooks），同時校驗 JSON 語法合法性。
