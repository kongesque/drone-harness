# Drone Harness

[English](README.md) | 繁體中文

用自然語言操控 DJI RoboMaster TT 無人機。輸入「起飛，飛一個 1 公尺的正方形」，
代理程式就會擬定飛行計畫。Python 伺服器依飛行範圍設定檢查計畫，再逐步執行並將結果回報給網頁介面。
使用內建模擬器，無須實體無人機也能測試相同的飛行流程。

**目前狀態：** 在模擬器中可正常運作。2026-12-20 首次在實體 TT 上試飛：起飛、懸停、旋轉、
升降、前後移動、Esc 暫停與自然語言計畫皆已試過。

## 執行

需要 [uv](https://docs.astral.sh/uv/)、Node 24、pnpm 10.28.2 和 zsh（macOS／Linux，Windows 請用 WSL）。

### 啟動飛行伺服器

在專案根目錄啟動模擬器。啟動指令會在第一次執行時建立 Python 3.12 環境，
飛行 API 會在 `127.0.0.1:8766` 監聽。

```bash
cd server && ./scripts/start-sim.command
```

### 啟動網頁介面

另開一個終端機，在專案根目錄執行下列指令。

```bash
cd web/app && pnpm install --frozen-lockfile && pnpm dev
```

開啟 <http://localhost:5173>，選擇 **Simulator**，輸入 `/dsl tk(1);sq(1);ld;` 起飛、
飛出正方形航線，再降落。直接輸入 DSL 或選用內建的預設計畫都不需要 API 金鑰。

要用自然語言下指令，請將 `server/.env.example` 複製為 `server/.env`，填入
`DEEPSEEK_API_KEY`，再重新啟動飛行伺服器。

## 代理程式架構

```mermaid
flowchart LR
    UI["React 網頁介面"] <-->|"透過 Vite 傳送指令與接收事件串流"| API["本機飛行 API"]
    API <--> Bridge["事件轉接層"]
    Bridge <-->|"任務指令與事件"| Session[FlightSession]
    Bridge -->|"任務事件與對話紀錄"| SQLite[(SQLite)]
    Session <-->|"擬定與審查 DSL"| Planner["DeepSeek 規劃器"]
    Session -->|"通過檢查的步驟"| Executor["飛行執行器"]
    Executor <-->|"SDK 指令與遙測"| Driver["Tello 驅動程式"]
    Driver --> Sim[SimTello]
    Driver --> TT[DJI RoboMaster TT]
```

1. **規劃。** [`FlightSession`](server/src/drone_harness/mission.py) 管理單次飛行和對話紀錄。
   [規劃器](server/src/drone_harness/planner/llm.py) 依照操作者指令、目前的飛行狀態、近期對話和可用的
   飛行技能，以飛行專用語言（DSL）擬定計畫，或請操作者補充資訊。預設計畫和 `/dsl` 則直接提供計畫。
2. **檢查與審查。** [DSL 編譯器](server/src/drone_harness/flight/dsl.py) 會展開複合技能和重複指令，
   再從目前的位置和姿態推演各步驟，檢查高度、離起飛點距離等限制。模型可以依照退回原因重新規劃。
   選用的 LLM 審查步驟可以提出問題或修改計畫，修訂版須通過相同檢查。直接輸入的 DSL 和預設計畫也會在飛行前接受檢查。
3. **核准與執行。** 實體無人機預設會等操作者核准。[執行器](server/src/drone_harness/flight/executor.py)
   透過相同的 [Tello 驅動程式](server/src/drone_harness/drone/driver.py) 在兩種模式逐步執行。
   高度和航向以遙測資料確認，偏離目標時可依規則修正一次。驅動程式根據移動指令估計水平位置。
   執行器在第一個失敗的步驟停止，操作者也能以 Hold 或 Land 中斷飛行。

網頁介面透過 Vite 的 `/api` 代理向 `POST /api/ui/command` 傳送指令，並從
`GET /api/ui/stream` 接收事件。[轉接層](server/src/drone_harness/api/bridge.py)
依[事件規格](docs/event-contract.md)傳送計畫、步驟和遙測事件，也會提供模擬器的實際位置等資料給 3D 視圖。
React 以同一個
[reducer](web/app/src/events/reducer.ts) 處理即時事件和已儲存的任務重播。
伺服器把事件和規劃器的對話紀錄存到 `server/runtime/chats.sqlite3`，供日後重播或接續任務。

## 測試

完成安裝後，在專案根目錄執行兩組測試。

```bash
(cd server && uv pip install --python .venv/bin/python -e ".[dev]" && .venv/bin/python -m pytest)
(cd web/app && pnpm test)
```

## 基準測試（Benchmark）

[基準測試程式](server/src/drone_harness/eval/runner.py)使用 75 個
[Talk-to-Fly](https://github.com/jackm-morgan/Talk-to-Fly) 情境（簡單、複合、複雜）評估飛行流程。
每次測試都建立新的模擬器與飛行工作階段。評分時以模擬器的實際狀態檢查情境要求，嚴格評分也會比較飛行軌跡和參考路徑。
需要 `DEEPSEEK_API_KEY`。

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
- [web/fixtures/README.md](web/fixtures/README.md)：重播測試共用的事件紀錄
- [docs/simulator.md](docs/simulator.md)：模擬器的運動模型與假設
- [docs/proposal.md](docs/proposal.md)：專案要驗證的問題
