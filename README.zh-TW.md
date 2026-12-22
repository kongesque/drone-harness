# Drone Harness

[English](README.md) | 繁體中文

用自然語言操控 DJI RoboMaster TT 無人機與內建模擬器。

## 飛行代理架構

`FlightSession` 一次管理一個飛行請求與其對話紀錄。它先透過規劃迴圈產生通過檢查的計畫，
再交給執行器逐步執行。操作者送出新請求時才會開始下一次飛行流程。
[工作階段程式碼](server/src/drone_harness/mission.py)

### 規劃迴圈

```mermaid
flowchart TD
    Request(["操作者提出請求"]) -->|"自然語言"| Budget{"還有規劃次數？"}
    Request -->|"預設計畫或直接輸入 DSL"| Gate["檢查最終計畫並套用核准設定"]
    Budget -->|"有"| Draft["請 DeepSeek 擬定草案"]
    Budget -->|"次數用完"| Stop(["結束請求"])
    Draft -->|"DSL 計畫"| Check{"編譯並推演草案"}
    Draft -->|"提出問題"| Reply["向操作者確認"]
    Draft -->|"模型呼叫失敗或請求取消"| Stop
    Check -->|"未通過，保留原因"| Budget
    Check -->|"通過"| Review["選用的審查與修訂檢查"]
    Review -->|"提出問題"| Reply
    Reply -->|"收到回答，更新規劃資訊"| Budget
    Reply -->|"跳過、逾時或無法取得回答"| Stop
    Review -->|"選定 DSL 計畫"| Gate
    Gate -->|"通過檢查，並在需要時獲得核准"| Execute(["進入執行迴圈"])
    Gate -->|"未通過檢查或未獲核准"| Stop
```

每次擬定草案時，規劃器會收到目前的飛行狀態、可用的飛行技能和對話紀錄。
編譯器將 DSL 展開成個別步驟，飛行限制檢查則從目前估計的位置和姿態推演各步驟。
互動規劃最多呼叫規劃器四次，包含提出釐清問題的呼叫。操作者最多會收到兩個問題。
審查失敗或修訂版未通過時，工作階段會保留原本有效的草案。
預設計畫和手動輸入的 DSL 也適用最終檢查與核准設定。實體飛行預設須由操作者核准。
[規劃與核准程式碼](server/src/drone_harness/mission.py) ·
[DSL 編譯器與飛行限制](server/src/drone_harness/flight/dsl.py)

### 執行迴圈

```mermaid
flowchart TD
    Start(["已核准的計畫"]) --> Ready{"步驟前檢查"}
    Ready -->|"通過"| Step["透過 TelloDriver 執行下一個步驟"]
    Ready -->|"取消或因低電量而降落"| Report(["回報執行結果"])
    Step --> Check["判讀 SDK 回應及適用的遙測資料"]
    Check -->|"可修正的高度或航向偏差"| Correct["修正一次，再讀取遙測資料"]
    Check -->|"無須修正或無法修正"| Result{"步驟結果"}
    Correct --> Result
    Result -->|"可繼續，且還有步驟"| Ready
    Result -->|"完成最後一步、失敗或取消"| Report
```

模擬器和實體 TT 使用相同的驅動程式介面。執行器會使用最新遙測資料檢查水平移動期間的高度，
並將水平距離標記為未驗證，由驅動程式根據移動指令估計位置。
Hold、Land 和 Emergency 可中斷執行，或停止等待模型或操作者回覆。
Hold 在解除前會阻擋新請求，Land 會要求降落，Emergency 則會阻擋新請求直到伺服器重新啟動。
[執行器](server/src/drone_harness/flight/executor.py) ·
[Tello 驅動程式](server/src/drone_harness/drone/driver.py)

### 飛行請求之間的回饋

事件轉接層將規劃狀態、步驟結果和遙測資料傳送給 React 網頁介面。執行結束後，
工作階段把可接受的步驟和執行結果加入對話紀錄。操作者送出後續指令時，
規劃器會收到最近 12 筆對話紀錄和目前的飛行狀態。SQLite 儲存事件紀錄供重播，
也保留對話紀錄以接續已儲存的任務。[事件規格](docs/event-contract.md)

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

## 評估（Evaluation）

在模擬器中執行 75 個 [Talk-to-Fly](https://github.com/jackm-morgan/Talk-to-Fly) 情境
（簡單、複合、複雜），並為每次飛行評分。DeepSeek 模型需要
`DEEPSEEK_API_KEY`；本機模型需要先啟動 [Ollama](https://ollama.com)。

它以評估伺服器執行，取代一般伺服器（請先停止一般伺服器：兩者都使用 8766 埠）。

**透過網頁介面**

```bash
cd server
.venv/bin/python -m drone_harness --baseline
```

網頁介面的側邊欄會出現 **Evaluation**。

- **Models** 顯示 3D 模擬器，並比較各模型使用完整流程（Harness）與只飛第一個計畫（First plan
  only）的結果。按 **New run**，選擇模型、計畫、思考程度與規模（Quick check：3 次飛行；Full：
  75 個情境 × 5 次），再按 **Start** 即可觀看飛行。點開一次執行可查看分數與每次飛行失敗的原因，
  也可以刪除它。
- **Feedback** 顯示模擬故障的實驗結果。

完整的模型比較與故障實驗從終端機執行：請見 [docs/evaluation.md](docs/evaluation.md)（英文）。

**透過終端機**

```bash
cd server
.venv/bin/python -m drone_harness --baseline --start                            # 完整：75 個情境 × 5 次
.venv/bin/python -m drone_harness --baseline --start --limit 3 --repetitions 1  # 快速檢查
DRONE_HARNESS_MODEL=deepseek-v4-pro .venv/bin/python -m drone_harness --baseline --start  # 換模型
DRONE_HARNESS_THINKING=1 .venv/bin/python -m drone_harness --baseline --start             # 開啟思考
```

執行結束時終端機會印出分數；按 Ctrl+C 可停止。若開著網頁介面，Evaluation 頁面也會顯示這次執行。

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
