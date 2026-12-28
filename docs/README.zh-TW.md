<p align="center">
  <img src="images/banner.webp" alt="Drone Harness：從上方看的紅色 RoboMaster TT，藍色格線背景（AI 修圖）" width="100%">
</p>

# Drone Harness

[English](../README.md) | 繁體中文

**用平常的話說出你想做的事，無人機就照著飛。** LLM 寫飛行計畫，程式檢查計畫是否安全，每飛完一步，再讀取無人機的感測器，確認有沒有做到。

適用於 DJI RoboMaster TT。沒有無人機？可以用模擬器，在有家具的 3D 房間裡試飛。

<table>
  <tr>
    <td width="50%" valign="top">
      <p align="center"><b>「起飛到 1 公尺，右轉 90 度，再降落」</b></p>
      <img src="images/demo1-turn.webp" alt="無人機起飛、右轉、降落，網頁同時檢查每一步" width="100%">
      <p>每一步都檢查過才飛下一步：高度 96 公分，轉了 88 度。</p>
    </td>
    <td width="50%" valign="top">
      <p align="center"><b>「找到我的可樂，靠近一點，再降落」</b></p>
      <img src="images/demo2-find-coke.webp" alt="無人機看到綠茶，繼續旋轉，找到可樂後降落" width="100%">
      <p>先看到綠茶，判斷不是，就繼續轉，直到找到可樂。</p>
    </td>
  </tr>
</table>

以上為實機飛行，以 2 倍速播放。

## 可以做什麼

- **聽得懂平常的話。** 在網頁輸入要求，無人機動作前，你會先看到計畫。
- **拒絕不安全的計畫。** 超出飛行範圍的計畫不會起飛。使用實體無人機時，每個計畫都要由你核准。
- **發現錯誤。** 轉彎不夠或指令遺失時，程式會修正。還是不行，無人機會懸停，由 LLM 重新規劃。
- **找東西。** 無人機用鏡頭四處看，能分辨哪一瓶才是你的。
- **自由選擇 LLM。** 支援 DeepSeek、OpenAI、Google Gemini、OpenRouter，也可以用 Ollama 或 LM Studio 執行本機模型。

## 沒有無人機？用模擬器

模擬的無人機在 3D 客廳裡飛行，也有自己的鏡頭。網頁、計畫和飛行限制都和實體無人機相同。

<table>
  <tr>
    <td width="50%" valign="top">
      <p align="center"><b>房間</b></p>
      <img src="images/simulator-room.webp" alt="模擬器的客廳：沙發、桌子、椅子、兩扇窗和起降墊，左邊有紅色瓶子，後面有藍色瓶子" width="100%">
      <p>藍色瓶子在沙發旁，紅色瓶子在書桌上。還有背包、蘋果和時鐘可以找。</p>
    </td>
    <td width="50%" valign="top">
      <p align="center"><b>「找到我的藍色瓶子」、「靠近一點」、「降落」</b></p>
      <img src="images/simulator-find.webp" alt="模擬的無人機看到紅色瓶子，繼續旋轉，找到藍色瓶子，飛近後降落" width="100%">
      <p>先看到紅色瓶子，判斷不是，再找到藍色瓶子，然後從 2.2 公尺飛近到 1.1 公尺。以 3 倍速播放。</p>
    </td>
  </tr>
</table>

實機飛行前，可以先在這裡測試新的要求。不過實體無人機沒有這麼準確，模擬的無人機也會直接穿過牆壁和家具。3D 房間需要安裝鏡頭搜尋（見下方），沒有安裝時，無人機會在空白的格線上飛行。

## 試用

需要 macOS、Linux，或使用 WSL 的 Windows，並安裝 [uv](https://docs.astral.sh/uv/)、[Node 24](https://nodejs.org) 和 [pnpm 10](https://pnpm.io/installation)。

```bash
git clone https://github.com/kongesque/drone-harness.git
cd drone-harness
./start.sh
```

第一次啟動會安裝套件。接著開啟 <http://127.0.0.1:5173>，在輸入框中選擇 **Simulator**。

**不用 LLM：** 自己輸入計畫。下面這行會起飛、飛一個正方形，再降落：

```text
/dsl tk(1);sq(1);ld;
```

**用平常的話：** 先在 **Settings, Models** 加入一個 LLM。雲端模型需要 API 金鑰。本機模型不需要金鑰，請安裝 [Ollama](https://ollama.com)，並執行 `ollama pull gemma4:e4b-it-qat`（6 GB）。接著輸入，例如：

```text
起飛，飛一個邊長 1 公尺的正方形，再降落
```

**找東西：** 安裝鏡頭搜尋，需要數 GB，完成後重新啟動：

```bash
uv pip install --python server/.venv/bin/python -e "server[vision]"
```

模擬器會顯示 3D 房間。輸入 "Find my blue bottle."，找到後再輸入 "Get closer."

## 飛實體無人機

1. 清空無人機周圍的場地。
2. 開啟 RoboMaster TT，連上它的 Wi-Fi（`RMTT-xxxxxx` 或 `TELLO-xxxxxx`）。
3. 在網頁選擇 **Drone**，等待連線。
4. 輸入要求，看過計畫後按 **Approve plan**。

電腦連上無人機的 Wi-Fi 時，雲端 LLM 仍然需要網路，請使用第二個網路，或改用本機模型。在 macOS 上如果找不到無人機，請在「隱私權與安全性」的「區域網路」允許終端機。

**起飛前，請先知道怎麼停止：**

| 停止方式 | 結果 |
|---|---|
| Esc | 無人機停止並懸停 |
| `/land` | 無人機降落 |
| `/kill`，再按住 Enter 1 秒 | 馬達立即停止，飛行中的無人機會墜落 |

Wi-Fi 中斷時，這些指令都傳不到無人機，無人機約 15 秒後會自行降落。因此請低飛，並保持下方淨空。

預設最高飛 2.5 公尺、離起點最遠 5 公尺，電量低於 20% 時不會起飛。可以在 **Settings, Safety** 修改。

## 運作方式

![LLM 寫計畫，筆電檢查計畫並逐步飛行，無人機傳回感測器讀數](images/architecture-zh.png)

1. **規劃。** LLM 把你的要求寫成簡短的計畫。要求不清楚時，它會先問你。
2. **檢查。** 程式用飛行限制檢查每一步，也比對計畫和你說的話。如果少了什麼，例如沒有降落，LLM 就要重寫。
3. **飛行。** 無人機飛一步，程式再讀取高度和航向。
4. **修正。** 某一步出錯時，先由固定規則修正。仍然不對，LLM 就根據感測器讀數重新規劃。

**找東西。** 電腦上的 YOLO26 找出所有瓶子，再由 LLM 看圖判斷哪一瓶是你的。

**為什麼可以放心用 LLM。** LLM 不會直接控制無人機，只能用幾個簡單的指令寫計畫，而且程式會檢查每一個指令：

| 指令 | 作用 |
|---|---|
| `tk(1)` `ld` `rtl` | 起飛到 1 公尺、降落、飛回起點並降落 |
| `mf(1)` `mb(1)` `ml(1)` `mr(1)` | 前進、後退、左移、右移，單位為公尺 |
| `mu(0.5)` `md(0.5)` | 上升、下降 |
| `tcw(90)` `tccw(90)` | 右轉、左轉，單位為度 |
| `hv(5)` | 懸停 5 秒 |
| `sq(1)` `crc(1)` | 飛正方形或圓形 |
| `4{mf(1);tcw(90)}` | 重複 4 次 |
| `find(coke bottle)` `near` | 旋轉到鏡頭看到它，再飛近 |

更多細節請見 [architecture.md](architecture.md)（英文）。

## 效果如何

| 測試 | 在哪裡測 | 通過 |
|---|---|:---:|
| 為新的要求寫出正確的計畫 | 沒有飛行 | 58 / 60 |
| 指令遺失，或轉向、升降不足時，修正回來 | 模擬器 | 78 / 80 |
| 找到正確的東西 | 模擬器 | 46 / 48 |
| 懸停，或轉 90 度 | 實體無人機 | 9 / 10 |
| 前進 1 公尺，誤差在 30 公分內 | 實體無人機 | 1 / 5 |
| 找到正確的瓶子 | 實體無人機 | 9 / 11 |

最後一列共飛了 17 次，其中 6 次不列入計算：4 次是電池或連線問題，2 次由我們手動停止。

**飛無人機需要 LLM 嗎？** 要理解要求，LLM 很有幫助：只看關鍵字的程式，60 個計畫只對了 46 個。要修正錯誤，在這些測試中並不需要：簡單的規則和加上 LLM 的結果一樣好。

**該選哪個模型？** 同樣 75 個指令，每個模型在模擬器中各飛 3 次：

| 模型 | 正確的飛行 |
|---|:---:|
| DeepSeek Flash（雲端） | 99% |
| Qwen 3.5 9B | 97% |
| Gemma 4 E4B | 95% |
| Granite 4.1 8B | 93% |
| Qwen 3.5 2B | 84% |
| Gemma 4 E2B | 83% |
| Qwen 3.5 0.8B | 62% |

模擬器測試的做法、更多結果與限制，請見 [docs/evaluation.md](evaluation.md)（英文）。第一次有計畫的實機測試共飛 30 次，通過 15 次，每次的紀錄都在 [docs/real-drone-flights.csv](real-drone-flights.csv)。

## 目前做不到的事

- **量測距離。** TT 量不到自己往前或往旁邊飛了多遠。程式會把這一步標記為「未驗證」，也無法修正：在模擬器中，有這種錯誤的 40 次飛行全都沒有修正回來。
- **避開障礙物。** 飛近目標時，如果有人擋在路上，無人機會停下。但它看不到牆壁和家具。
- **什麼都找得到。** YOLO26 認得 80 種東西。測試中只找過瓶子和背包。

## 修改程式

伺服器使用 Python，網頁使用 React 與 TypeScript。測試不需要無人機，也不需要 LLM。請先執行一次 `./start.sh`：

```bash
(cd server && uv pip install --python .venv/bin/python -e ".[dev]" && .venv/bin/python -m pytest)
(cd web/app && pnpm test)
```

以下文件為英文：

| 文件 | 內容 |
|---|---|
| [server/README.md](../server/README.md) | 飛行指令、限制、實體無人機與 API |
| [web/app/README.md](../web/app/README.md) | 網頁 |
| [docs/evaluation.md](evaluation.md) | 如何執行模擬器測試 |
| [docs/real-drone-tests.md](real-drone-tests.md) | 如何用實體無人機測試 |
| [docs/simulator.md](simulator.md) | 模擬器和 3D 房間 |
| [docs/real-tt-simulator.md](real-tt-simulator.md) | 另一個依照實機飛行紀錄調整的模擬器 |

歡迎在 issue 提出想法或回報問題。要修改程式，請先在模擬器中測試，再對 `main` 發 pull request。

## 致謝

飛行指令、規劃器設計與 75 個測試指令來自 [Talk-to-Fly](https://github.com/jackm-morgan/Talk-to-Fly)，`find` 和 `near` 是這個專案新增的。無人機連線使用 [DJITelloPy](https://github.com/damiafuentes/DJITelloPy)，鏡頭搜尋使用 [Ultralytics YOLO26](https://github.com/ultralytics/ultralytics)。

這個專案最初是兩位碩士生的課程專案，並使用 AI 程式助理（Claude Code）協助撰寫程式與文件。

## 授權

本專案採用 [MIT 授權](../LICENSE)。部分檔案屬於他人，依其各自的授權條款；選用的鏡頭搜尋會安裝 YOLO26，其授權為 AGPL-3.0。詳見 [third-party-notices.md](third-party-notices.md)。
