![Drone Harness：從上方看的紅色 RoboMaster TT，藍色格線背景（AI 修圖）](docs/images/banner.webp)

[English](README.md) | 繁體中文

**用平常的話說出你要做什麼。LLM 寫飛行計畫，程式檢查是否安全，
每一步都用無人機自己的感測器核對。**

用自然語言操控 DJI RoboMaster TT 無人機與內建模擬器，是碩士班期末專題。

- **起飛前先檢查計畫。** 超出飛行限制的計畫會被拒絕；實體無人機的每個計畫都要由你核准。
- **每一步都檢查。** 讀回高度、航向與挑戰卡資料，和這一步應有的結果比對。
- **失敗時會處理。** 先由固定規則修正或重送；還是不行，才請 LLM 寫新計畫。
- **用鏡頭找東西。** 說「找我的藍色瓶子」，無人機會原地旋轉直到看見它；說「靠近一點」就飛過去。
  目前只在模擬器中測試過。
- **全部看得到。** React 網頁介面即時顯示規劃、核准、每個步驟與遙測資料。
- **不需要無人機也能試用。** 模擬器使用相同的驅動程式介面。

## 結果

### 實體無人機：30 次紀錄飛行（2026-12-25）

| 測試 | 通過 | 情況 |
|---|---|---|
| 起飛、懸停、降落 | 5 / 5 | 高度 80–97 公分 |
| 右轉 90 度 | 4 / 5 | 86–90 度；1 次起飛沒有回覆 |
| 前進 1 公尺，不用挑戰卡 | 1 / 5 | 有量到的 3 次離標記 30–64 公分 |
| 四張挑戰卡上方飛正方形 | 0 / 5 | 量得到的 6 邊為 64–74 公分 |
| 故意讓旋轉不足，只用規則 | 0 / 5 | 跑完的 4 次都安全停在 71–72 度 |
| 同上，加上 LLM 重新規劃 | 5 / 5 | 結束時 87–89 度 |

在實體無人機上，規則對每個步驟只修正一次，因此 LLM 組的嘗試次數較多：這代表重新規劃在實機上
可行，不代表它勝過規則。旋轉不足是刻意製造的，測試期間程式也修正了三次。每一次飛行都記錄在
[docs/real-drone-flights.csv](docs/real-drone-flights.csv)，通過標準見
[測試指南](docs/real-drone-tests.md)（英文）。本系統於 2026-12-20 首次在實體 TT 上飛行。

### 模擬器

每種方法各飛 240 次，遇到相同的故障，重新規劃使用 DeepSeek：

| | 不檢查 | 規則 | 規則 + LLM 重新規劃 |
|---|---|---|---|
| 有故障時仍正確完成 | 120 / 240 | 193 / 240 | 193 / 240 |

**簡單說：無人機量得到的錯誤，固定規則就夠了。需要 LLM 的地方是看懂要求，
因為規則看不懂文字。**

檢查也有限制。讀數有雜訊時，檢查反而比不檢查差（40 次中 35 次對 40 次）；
量不到的左右位移，任何方法都無法修正。

在撰寫計畫本身（75 個情境各三次），DeepSeek 搭配本系統提供的情境資訊有 99% 正確，
六個本機模型為 62% 到 97%。

### 用鏡頭找東西（模擬器）

「找我的藍色瓶子」會變成 `find(blue bottle)`。無人機原地旋轉，由 YOLO 尋找瓶子，再由 DeepSeek
檢查畫面，因此會略過紅色的瓶子。說「靠近一點」，它就飛過去，停在約 1.1 到 1.35 公尺外。

成績來自一組盲測：24 個模擬房間，各飛兩次。題目由一個 AI 撰寫、另一個 AI 審查，
負責改進系統的 AI 從未看過。

| 正確完成的飛行（由 DeepSeek 規劃） | 改進前 | 改進後 |
|---|---|---|
| YOLO，加上 DeepSeek 檢查畫面 | 32 / 48 | 46 / 48 |
| 只用 YOLO | 24 / 48 | 42 / 48 |

這是小型測試，只有一張房間照片和三種可擺放的物品，而且 `find` 還沒有在實體無人機上飛過。
方法、完整成績與限制見 [docs/evaluation.md](docs/evaluation.md#object-search)（英文）。

## 實機飛行學到的事

| 問題 | 狀態 |
|---|---|
| 無人機自己降落了，程式卻以為還在飛 | 已修正：在地面且馬達停止 3 秒即視為已降落 |
| 起飛指令有時沒有回覆（30 次中 2 次） | 若無人機完全沒有動作，5 秒後再送一次。原因尚未證實 |
| 挑戰卡讀數不見 | 尚未解決。量不到的移動會標記出來，不用猜的 |
| 沒有挑戰卡時，TT 量不到距離 | 尚未解決。該步驟標記為未驗證 |

## 執行

需要 [uv](https://docs.astral.sh/uv/)、Node 24、pnpm 10.28.2 和 bash（macOS／Linux，Windows 請用 WSL）。

```bash
./start.sh
```

它會安裝缺少的套件，並同時啟動飛行伺服器與網頁介面。開啟 <http://127.0.0.1:5173>，網頁預設使用實體無人機；沒有無人機時，請在輸入框中選擇 **Simulator**，網頁會記住你的選擇。

沒有模型時，可輸入 `/dsl tk(1);sq(1);ld;`（起飛、飛正方形、降落）。要用自然語言下指令，請開啟
**Settings, Models**，新增模型供應商並輸入 API 金鑰。本機模型不需要金鑰：請見
[server/README.md](server/README.md#quick-start)（英文）。

**用鏡頭找東西是選用功能**，因為需要 PyTorch（數 GB）。安裝一次，然後重新啟動：

```bash
uv pip install --python server/.venv/bin/python -e "server[vision]"
```

之後模擬器會在一個有家具的 3D 房間裡飛行，網頁會顯示房間，以及無人機鏡頭看到的畫面。輸入 "Find my blue bottle."，
找到後再輸入 "Get closer." 沒有安裝時，模擬器仍在空白格線上飛行。

## 運作方式

```
你的話 → LLM 計畫 → 限制檢查 → 你核准 → 飛一步 → 檢查感測器
            ↑                                        │
            └────── 規則修不好時，寫新計畫 ──────────┘
```

規劃迴圈、執行迴圈與飛行請求之間的回饋，見 [ARCHITECTURE.md](ARCHITECTURE.md)（英文）。

## 測試

```bash
(cd server && uv pip install --python .venv/bin/python -e ".[dev]" && .venv/bin/python -m pytest)
(cd web/app && pnpm test)
```

## 評估（Evaluation）

在模擬器中執行 75 個 [Talk-to-Fly](https://github.com/jackm-morgan/Talk-to-Fly) 情境
（簡單、複合、複雜）並為每次飛行評分，另外比較各策略在模擬故障下的表現。全部從終端機執行，
不需要啟動伺服器或網頁介面。DeepSeek 模型需要先在 **Settings, Models** 儲存 API 金鑰；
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
- 不要 commit `providers.json` 或 API 金鑰。
- 在分支上開發，再開 PR 合併到 `main`。

## 分工

兩人小組。我負責網頁介面、後端與實機飛行測試；組員負責模型測試、基準測試與評估。

飛行語言、規劃器設計與 75 個評估情境以
[Talk-to-Fly](https://github.com/jackm-morgan/Talk-to-Fly) 為基礎
（[授權聲明](THIRD-PARTY-NOTICES.md)，英文）。

## 更多文件（英文）

- [ARCHITECTURE.md](ARCHITECTURE.md)：規劃、執行與回饋迴圈
- [server/README.md](server/README.md)：飛行 DSL、安全限制、實體無人機、API
- [web/app/README.md](web/app/README.md)：前端程式結構
- [docs/real-drone-tests.md](docs/real-drone-tests.md)：實體無人機測試指南
- [docs/real-drone-flights.csv](docs/real-drone-flights.csv)：30 次紀錄飛行
- [docs/fair-baseline.md](docs/fair-baseline.md)：LLM 只讀一次要求與重新規劃的比較
- [docs/proposal.md](docs/proposal.md)：專案要驗證的問題
- [PROGRESS.md](PROGRESS.md)：已完成與尚待進行的工作

## 授權

[MIT](LICENSE)。部分檔案屬於其他作者，依其各自的授權條款：請見
[THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md)。
