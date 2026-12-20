# Drone Harness

[English](README.md) | 繁體中文

用自然語言操控 DJI RoboMaster TT 無人機。

輸入「起飛，飛一個 1 公尺的正方形」，LLM 會產生簡短的飛行計畫，伺服器檢查是否安全，
無人機再一步一步執行，每一步完成後都會讀取遙測資料確認結果。內建模擬器，不需要實體無人機也能開發。

**目前狀態：** 在模擬器中可正常運作。2026-12-20 首次在實體 TT 上試飛：起飛、懸停、旋轉、
升降、前後移動、Esc 暫停與自然語言計畫皆已試過。

## 專案結構

- `server/`：Python 飛行伺服器（規劃器、安全檢查、模擬器、無人機驅動程式、API）
- `web/app/`：React 網頁介面
- `docs/`：計畫書、事件規格、硬體與模擬器說明

## 執行

需要 [uv](https://docs.astral.sh/uv/)、Node 24、pnpm 10.28.2 和 zsh（macOS／Linux，Windows 請用 WSL）。

```bash
# 終端機 1：飛行伺服器（模擬器）
cd server && ./scripts/start-sim.command

# 終端機 2：網頁介面
cd web/app && pnpm install && pnpm dev
```

開啟 <http://localhost:5173>，輸入 `/dsl tk(1);sq(1);ld;`（起飛、飛正方形、降落）。

要用自然語言下指令，請執行 `cp server/.env.example server/.env`，
在檔案中填入 `DEEPSEEK_API_KEY`，然後重新啟動伺服器。

## 測試

```bash
cd server && uv pip install --python .venv/bin/python -e ".[dev]" && .venv/bin/python -m pytest
cd web/app && pnpm test
```

## 基準測試（Benchmark）

在模擬器中執行 75 個 [Talk-to-Fly](https://github.com/jackm-morgan/Talk-to-Fly) 情境
（簡單、複合、複雜），並為每次飛行評分。需要 `DEEPSEEK_API_KEY`。

```bash
cd server
.venv/bin/python -m drone_harness --baseline              # 完整執行：75 個情境 × 5 次
.venv/bin/python -m drone_harness --baseline --limit 3 --repetitions 1   # 快速檢查
```

在網頁介面的側邊欄開啟 **Benchmark**，可查看進度、各類別分數，以及每個情境失敗的原因。
結果存放在 `server/runtime/baselines/<時間戳記>/`。更多選項請見 [server README](server/README.md#baseline-evaluation)。

## 規則

- 請使用模擬器。只有在雙方都同意時才飛實體無人機。
- 不要 commit `.env` 或 API 金鑰。
- 在分支上開發，再開 PR 合併到 `main`。

## 更多文件（英文）

- [server/README.md](server/README.md)：飛行 DSL、安全限制、實體無人機、API
- [web/app/README.md](web/app/README.md)：前端程式結構
- [docs/proposal.md](docs/proposal.md)：專案要驗證的問題
