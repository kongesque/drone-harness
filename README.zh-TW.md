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
    Budget -->|"有"| Draft["請 LLM 擬定草案"]
    Budget -->|"次數用完"| Stop(["結束請求"])
    Draft -->|"DSL 計畫"| Check{"編譯並推演草案"}
    Draft -->|"提出問題"| Reply["向操作者確認"]
    Draft -->|"模型呼叫失敗或請求取消"| Stop
    Check -->|"未通過或與要求不符，保留原因"| Budget
    Reply -->|"收到回答，更新規劃資訊"| Budget
    Reply -->|"跳過、逾時或無法取得回答"| Stop
    Check -->|"通過"| Gate
    Gate -->|"通過檢查，並在需要時獲得核准"| Execute(["進入執行迴圈"])
    Gate -->|"未通過檢查或未獲核准"| Stop
```

LLM 預設使用 DeepSeek，也可以透過 Ollama 使用本機模型。每次擬定草案時，規劃器會收到可用的
飛行技能、幾個解題範例，以及由程式整理成文字的飛行狀態和先前指令。它會先列出要求中的各個部分，
再寫出計畫。編譯器將 DSL 展開成個別步驟，飛行限制檢查則從目前估計的位置和姿態推演各步驟。
接著，程式會比對計畫與要求的文字；若缺少降落或某個尺寸，就請規劃器再檢查一次。
互動規劃最多呼叫規劃器四次，包含提出釐清問題的呼叫。操作者最多會收到兩個問題。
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
    Check -->|"可修正的高度、航向或挑戰卡測得的偏差，或指令遺失"| Correct["修正或重送一次，再讀取遙測資料"]
    Check -->|"無須修正或無法修正"| Result{"步驟結果"}
    Correct --> Result
    Result -->|"可繼續，且還有步驟"| Ready
    Result -->|"完成最後一步或取消"| Report
    Result -->|"步驟失敗"| Replan{"由 LLM 規劃、已開啟 LLM 重新規劃，且還有次數？"}
    Replan -->|"是：將預期與實際狀態交給 LLM"| Recovery["復原計畫：檢查、比對、核准"]
    Replan -->|"否"| Report
    Recovery -->|"接受"| Ready
    Recovery -->|"沒有可用的計畫"| Report
```

執行器會自行修正每個步驟一次；若旋轉或升降指令沒有送達，也會重送一次。
在模擬器中使用 `--strategy rule_based` 時，兩者各可做到三次。

如果步驟仍然失敗，無人機會懸停，規劃器則會收到預期狀態、感測器觀測到的狀態、
這個步驟還沒飛完的部分，以及剩下的步驟。復原計畫和一般計畫一樣要通過飛行限制檢查。
程式也會推演這份計畫，並與原計畫剩下的部分比對；若終點不同，會退回一次。
每次飛行最多復原兩次，之後就會停止並回報原因。模擬器預設開啟這項功能
（`--strategy llm_replan`）。在實體無人機上必須自行指定，而且每個復原計畫都要由操作者核准。
預設計畫和手動輸入的 DSL 不會進行復原。

模擬器和實體 TT 使用相同的驅動程式介面。執行器會使用最新遙測資料檢查水平移動期間的高度，
並將水平距離標記為未驗證，由驅動程式根據移動指令估計位置；若已開啟挑戰卡（mission pad）
且測得這次移動，則以測量結果為準。
Hold、Land 和 Emergency 可中斷執行，或停止等待模型或操作者回覆。
Hold 在解除前會阻擋新請求，Land 會要求降落，Emergency 則會阻擋新請求直到伺服器重新啟動。
[執行器](server/src/drone_harness/flight/executor.py) ·
[Tello 驅動程式](server/src/drone_harness/drone/driver.py)

### 飛行請求之間的回饋

事件轉接層將規劃狀態、步驟結果和遙測資料傳送給 React 網頁介面。執行結束後，
工作階段把可接受的步驟和執行結果加入對話紀錄。操作者送出後續指令時，
規劃器會收到最近 12 筆指令和目前的飛行狀態。SQLite 儲存事件紀錄供重播，
也保留對話紀錄以接續已儲存的任務。[事件規格](docs/event-contract.md)

**目前狀態：** 在模擬器中可正常運作。2026-12-20 首次在實體 TT 上試飛：起飛、懸停、旋轉、
升降、前後移動、Esc 暫停與自然語言計畫皆已試過。2026-12-21 試飛左右移動，2026-12-22 在四張挑戰卡
上方飛出正方形。LLM 的復原計畫目前只在模擬器中飛過。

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
在檔案中填入 `DEEPSEEK_API_KEY`，然後重新啟動伺服器。本機模型不需要金鑰：請見
[server/README.md](server/README.md#quick-start)（英文）。

## 測試

```bash
(cd server && uv pip install --python .venv/bin/python -e ".[dev]" && .venv/bin/python -m pytest)
(cd web/app && pnpm test)
```

## 評估（Evaluation）

在模擬器中執行 75 個 [Talk-to-Fly](https://github.com/jackm-morgan/Talk-to-Fly) 情境
（簡單、複合、複雜）並為每次飛行評分，另外比較各策略在模擬故障下的表現。全部從終端機執行，
不需要啟動伺服器或網頁介面。DeepSeek 模型需要在 `server/.env` 設定 `DEEPSEEK_API_KEY`；
本機模型需要先啟動 [Ollama](https://ollama.com)。

```bash
cd server
.venv/bin/python -m drone_harness.eval models --quick                  # 本機模型：只檢查 3 個情境
.venv/bin/python -m drone_harness.eval models                          # 本機模型：75 個情境 × 3 次，三種設定
.venv/bin/python -m drone_harness.eval models --models deepseek-flash  # 同樣的測試，改用 DeepSeek
.venv/bin/python -m drone_harness.eval feedback                        # 故障實驗
```

結果存放在 `server/runtime/models/` 與 `server/runtime/feedback/<時間戳記>/`，表格在其中的
`summary.md`。中斷的 `models` 用同一指令即可接續；`feedback` 請加上 `--out <資料夾>`。
詳見 [docs/evaluation.md](docs/evaluation.md)（英文）。

## 規則

- 請使用模擬器。只有在雙方都同意時才飛實體無人機。
- 不要 commit `.env` 或 API 金鑰。
- 在分支上開發，再開 PR 合併到 `main`。

## 更多文件（英文）

- [server/README.md](server/README.md)：飛行 DSL、安全限制、實體無人機、API
- [web/app/README.md](web/app/README.md)：前端程式結構
- [docs/real-drone-tests.md](docs/real-drone-tests.md)：實體無人機測試指南
- [docs/proposal.md](docs/proposal.md)：專案要驗證的問題
- [PROGRESS.md](PROGRESS.md)：已完成與尚待進行的工作

## 授權

[MIT](LICENSE)。部分檔案屬於其他作者，依其各自的授權條款：請見
[THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md)。
