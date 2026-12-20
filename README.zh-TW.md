# Drone Harness

[English](README.md) | 繁體中文

用自然語言操控 DJI RoboMaster TT 無人機與內建模擬器。

## 飛行代理架構

`FlightSession` 一次協調一個飛行請求，管理對話紀錄，並決定計畫何時可以執行。
DeepSeek 負責提出計畫，伺服器負責驗證計畫與操控無人機。
[工作階段程式碼](server/src/drone_harness/mission.py)

```mermaid
flowchart TD
    UI["React 網頁介面"] <-->|"指令與事件"| Bridge["HTTP API 與事件轉接層"]
    Bridge <--> Session[FlightSession]
    Session <-->|"規劃、審查與釐清"| Planner["DeepSeek 規劃器"]
    Session <-->|"編譯與推演"| DSL["飛行 DSL 與飛行限制"]
    Session <-->|"核准的步驟與結果"| Executor["飛行執行器"]
    Executor <-->|"SDK 指令與遙測"| Driver["Tello 驅動程式"]
    Driver --- Sim["模擬器"]
    Driver --- TT[RoboMaster TT]
```

1. **擬定計畫。** 規劃器根據操作者指令、目前的飛行狀態、任務對話紀錄和可用的飛行技能，
   以飛行專用語言（DSL）擬定計畫，或請操作者補充資訊。工作階段會等操作者回答後再繼續。
   [規劃器](server/src/drone_harness/planner/llm.py)
2. **驗證計畫。** 編譯器將複合技能和重複指令展開成個別步驟，再從目前的位置和姿態推演各步驟是否符合飛行限制。
   工作階段可把退回原因交給規劃器重新擬定。選用的 LLM 審查可提出修訂或要求補充資訊。
   修訂計畫、預設計畫和手動輸入的 DSL 都經過相同檢查。
   [編譯器與飛行限制](server/src/drone_harness/flight/dsl.py)
3. **核准與執行。** 工作階段驗證最終計畫並套用核准設定。實體無人機預設需要操作者核准。
   執行器依序執行檢查通過的步驟，模擬器和實體無人機使用相同的驅動程式介面。
   [執行器](server/src/drone_harness/flight/executor.py)
4. **確認與回應。** 執行器以最新遙測資料確認高度和航向，必要時可依規則修正一次。
   水平位置根據已下達的移動指令推算。步驟失敗會結束當次飛行，Hold 或 Land 可中斷等待模型回覆或執行中的飛行。
   工作階段會記錄執行的步驟和結果，供下次規劃時參考。
   [驅動程式](server/src/drone_harness/drone/driver.py)

瀏覽器傳送指令並呈現伺服器的事件串流。事件轉接層發布規劃、步驟和遙測事件。
SQLite 儲存事件紀錄供重播，也保留對話紀錄以接續任務。
[事件規格](docs/event-contract.md)

**目前狀態：** 在模擬器中可正常運作。2026-12-20 首次在實體 TT 上試飛：起飛、懸停、旋轉、
升降、前後移動、Esc 暫停與自然語言計畫皆已試過。

## 執行

需要 [uv](https://docs.astral.sh/uv/)、Node 24、pnpm 10.28.2 和 zsh（macOS／Linux，Windows 請用 WSL）。

```bash
# 終端機 1：飛行伺服器（模擬器）
cd server && ./scripts/start-sim.command
```

### 啟動網頁介面

```bash
# 終端機 2：網頁介面
cd web/app && pnpm install && pnpm dev
```

開啟 <http://localhost:5173>，輸入 `/dsl tk(1);sq(1);ld;`（起飛、飛正方形、降落）。

要用自然語言下指令，請執行 `cp server/.env.example server/.env`，
在檔案中填入 `DEEPSEEK_API_KEY`，然後重新啟動伺服器。

## 測試

```bash
(cd server && uv pip install --python .venv/bin/python -e ".[dev]" && .venv/bin/python -m pytest)
(cd web/app && pnpm test)
```

## 基準測試（Benchmark）

在模擬器中執行 75 個 [Talk-to-Fly](https://github.com/jackm-morgan/Talk-to-Fly) 情境
（簡單、複合、複雜），並為每次飛行評分。需要 `DEEPSEEK_API_KEY`。

它以基準測試伺服器執行，取代一般伺服器（請先停止一般伺服器：兩者都使用 8766 埠）。

**透過網頁介面**

```bash
cd server
.venv/bin/python -m drone_harness --baseline
```

網頁介面的側邊欄會出現 **Benchmark**。選擇模型、思考程度與規模（快速檢查：3 個情境；完整：
75 個情境 × 5 次），按 **Start**，即可觀看 3D 飛行、各類別分數，以及每個情境失敗的原因。
舊的執行結果可在其頁面刪除。

**透過終端機**

```bash
cd server
.venv/bin/python -m drone_harness --baseline --start                            # 完整：75 個情境 × 5 次
.venv/bin/python -m drone_harness --baseline --start --limit 3 --repetitions 1  # 快速檢查
DRONE_HARNESS_MODEL=deepseek-v4-pro .venv/bin/python -m drone_harness --baseline --start  # 換模型
DRONE_HARNESS_THINKING=1 .venv/bin/python -m drone_harness --baseline --start             # 開啟思考
```

執行結束時終端機會印出分數；按 Ctrl+C 可停止。若開著網頁介面，Benchmark 頁面也會顯示這次執行。

結果存放在 `server/runtime/baselines/<時間戳記>/`。更多選項（`--suite full`、`--categories`、
`--one-shot`、`--regrade`）請見 [server README](server/README.md#baseline-evaluation)。

## 規則

- 請使用模擬器。只有在雙方都同意時才飛實體無人機。
- 不要 commit `.env` 或 API 金鑰。
- 在分支上開發，再開 PR 合併到 `main`。

## 更多文件（英文）

- [server/README.md](server/README.md)：飛行 DSL、安全限制、實體無人機、API
- [web/app/README.md](web/app/README.md)：前端程式結構
- [docs/proposal.md](docs/proposal.md)：專案要驗證的問題
