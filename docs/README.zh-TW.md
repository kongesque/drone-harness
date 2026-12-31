# Drone Harness

[English](../README.md) | 繁體中文

用文字告訴 DJI RoboMaster TT 要做什麼。LLM 寫飛行計畫，程式在起飛前檢查計畫，每飛完一步再用感測器確認。也有模擬器，沒有無人機也能用。

<p align="center">
  <img src="images/demo2-find-coke.webp" alt="無人機略過綠茶，找到可樂後降落"><br>
  「找到我的可樂，靠近一點，再降落。」實機飛行，經過剪輯，以 2 倍速播放。
</p>

## 試用

需要 macOS、Linux 或 WSL，並安裝 [uv](https://docs.astral.sh/uv/)、[Node 24](https://nodejs.org) 和 [pnpm 10](https://pnpm.io/10.x/installation)。

```bash
git clone https://github.com/kongesque/drone-harness.git
cd drone-harness
./start.sh
```

第一次啟動會安裝套件。接著開啟 <http://127.0.0.1:5173>，選擇 **Simulator**，把下面這行貼到訊息框。它會飛一個正方形，不需要 LLM：

```text
/dsl tk(1);sq(1);ld;
```

想用平常的話，請在 **Settings, Models** 加入雲端模型和 API 金鑰。想用本機模型，請安裝 [Ollama](https://ollama.com)，再執行 `ollama pull gemma4:e4b-it-qat`（6 GB）。

想用鏡頭找東西，請安裝 vision 套件（數 GB）後重新啟動。模擬器會顯示 3D 房間，可以試試 "Find my blue bottle"。

```bash
uv pip install --python server/.venv/bin/python -e "server[vision]"
```

## 飛實體無人機

1. 清空無人機周圍的場地。
2. 開啟無人機，連上它的 Wi-Fi（`RMTT-xxxxxx` 或 `TELLO-xxxxxx`）。
3. 在網頁選擇 **Drone**，等待連線。
4. 在 **Settings, Safety** 確認 **Approve first plan** 和 **Approve replans** 都已開啟。
5. 輸入要求，看過計畫後按 **Approve plan**。

無人機的 Wi-Fi 沒有網路，使用雲端模型時需要第二個網路連線。要找東西的話，請在連上之前先完成[鏡頭設定](../server/README.md#finding-things-with-the-camera)。

起飛前，請先知道怎麼停止：

| 停止方式 | 結果 |
|---|---|
| 執行飛行計畫時，在網頁按 Esc | 計畫停止，無人機懸停 |
| 輸入 `/land`，按 Enter | 無人機降落 |
| 輸入 `/kill`，按住 Enter 1 秒 | 馬達停止，飛行中的無人機會墜落 |
| 網頁沒有回應：在終端機按 Ctrl+C | 伺服器會嘗試讓無人機降落，然後關閉 |

Wi-Fi 中斷時，這些方法都沒有作用。無人機會飛完目前的動作，約 15 秒後自行降落。降落前請不要靠近。請低飛，並保持下方淨空。

## 運作方式

1. LLM 把要求寫成簡短的計畫，例如 `tk(1);tcw(90);ld;`。它不會直接控制無人機。
2. 程式用飛行限制和你說的話檢查計畫。使用實體無人機時，除非你關閉核准，否則計畫要先由你核准。
3. 無人機飛一步，程式讀取高度和航向。
4. 某一步出錯時，先由固定規則修正。還是不行，無人機會懸停，由 LLM 重新規劃。

找東西時，YOLO26 先找出同類的物品，再由看得懂圖片的 LLM（DeepSeek 或 Qwen 3.5 2B）判斷哪一個是你的。

## 結果

| 測試 | 在哪裡測 | 通過 |
|---|---|:---:|
| 為新的要求寫出正確的計畫 | 沒有飛行 | 58 / 60 |
| 指令遺失，或轉向、升降不足時，修正回來 | 模擬器 | 78 / 80 |
| 找到正確的東西，或說出它不在 | 模擬器 | 46 / 48 |
| 懸停，或轉 90 度 | 實體無人機 | 9 / 10 |
| 前進 1 公尺，誤差在 30 公分內 | 實體無人機 | 1 / 5 |
| 找到正確的瓶子 | 實體無人機 | 9 / 11 |

前進 1 公尺的測試中，有一次沒有起飛，一次降落後沒有量測。最後一列共飛了 17 次，其中 6 次不列入計算：4 次是電池或連線問題，2 次由我們手動停止。第一次有計畫的實機測試共飛 [30 次](real-drone-flights.csv)，通過 15 次。

LLM 有助於理解要求：只看關鍵字的程式，60 個計畫只對了 46 個。但在這些測試中，LLM 對修正錯誤沒有幫助：只用簡單的規則，結果一樣好。更多結果和七個模型的比較，請見 [evaluation.md](evaluation.md)（英文）。

## 限制

- 沒有任務卡（mission pad）時，TT 量不到自己往前或往旁邊飛了多遠，所以程式無法修正。
- 它看不到牆壁和家具。
- 它能找 80 種東西，只測試過瓶子和背包。

## 文件（英文）

- [伺服器](../server/README.md)：飛行指令、設定與測試
- [網頁](../web/app/README.md)
- [架構](architecture.md)
- [模擬器](simulator.md)
- [實機測試](real-drone-tests.md)

## 致謝

飛行指令、規劃器設計與 75 個測試指令來自 [Talk-to-Fly](https://github.com/jackm-morgan/Talk-to-Fly)。無人機連線使用 [DJITelloPy](https://github.com/damiafuentes/DJITelloPy)，鏡頭搜尋使用 [Ultralytics YOLO26](https://github.com/ultralytics/ultralytics)。

這個專案最初是兩位碩士生的課程專案，並由 Claude Code 協助撰寫程式與文件。

[MIT 授權](../LICENSE)。YOLO26 的授權為 AGPL-3.0，部分檔案依其[各自的授權條款](third-party-notices.md)。
