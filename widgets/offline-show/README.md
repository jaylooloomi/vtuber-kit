# 離線主播程式（offline-show）

照腳本演出的貓耳主持人。看 3D 貪食蛇對戰，依節目腳本講解，遇到三種模擬突發事件會自己處理；處理不了時喚醒外部導播，導播接手後再交還。

- 只聽 `127.0.0.1`，不連任何外部服務，不需要金鑰、不開直播。
- 語音目前用靜音加字幕；有本機語音檔的句子才會播（見「語音」）。
- 不改 `widgets/ai-host/` 的行為：遊戲與主持人以引用方式使用（`/shared/...`），沒有複製或修改。

## 目錄

| 路徑 | 內容 |
| --- | --- |
| `show/registry.json` | 登記的資源 ID（場景、表情、姿勢、特效、音效）。腳本只能引用這裡的 ID |
| `show/script.py` | 腳本 schema 與驗證，未知 ID、未知欄位、時間倒退都會失敗 |
| `show/engine.py` | 狀態機：主線時間、突發事件、lease 與交接、指令白名單與回執、喚醒 |
| `show/model.py` | 觀眾提問的模型呼叫（一次、3 秒、無工具權限，沿用本機 Claude Code 登入） |
| `server.py` | 本機伺服器：播出頁、控制端點、`--sim` 模擬注入 |
| `control.py` | 本機控制 CLI |
| `web/` | 播出頁（貓耳主持人、3D 貪食蛇、字幕、安全畫面、結束畫面） |
| `examples/synthetic-script.json` | 合成範例腳本（不是節目台詞），供 schema 與測試使用 |
| `tools/rehearse.py` | 彩排錄影：Playwright 開播出頁、錄影、計數、轉 720p mp4 |
| `tests/` | 流程測試（假時鐘、假模型、假導播）與 HTTP 安全測試 |
| `rehearsal-local/` | 本機產物（節目 JSON、錄影、紀錄、語音檔）。已被 `.gitignore` 排除，不進版控 |

## 開始

需要 Python 3.10 以上。播出頁用 Chromium 的 WebGL，建議有獨立顯示卡或能用硬體加速的電腦。

```bash
cd widgets/offline-show
python server.py --script examples/synthetic-script.json
```

打開 <http://127.0.0.1:8777/>，按「開始演出」。埠號可用 `OFFLINE_SHOW_PORT` 或 `--port` 改。

## 控制權與導播 CLI

同一時間只有一方有控制權：`program`（程式）或 `director`（導播）。導播接手要先 `take`，拿到帶期限的 lease；之後每個指令都要帶 lease。

```bash
python control.py take --by director          # 接手（lease 存到 rehearsal-local/lease.json）
python control.py goto_cue --cue C2           # 跳到某個 cue
python control.py say --text "現在換我講"       # 60 字以內
python control.py scene --scene safe          # main / safe / ending
python control.py reload_game                 # 重開遊戲，等播出頁回執
python control.py renew                       # 續期（lease 預設 30 秒）
python control.py release --to C1             # 交還，從指定 cue 接回（不指定就從最後的安全 cue）
python control.py stop                        # 緊急停止：任何時候、不論誰有控制權都有效
python control.py status | log | handovers
```

白名單：`take`、`renew`、`release`、`pause`、`resume`、`goto_cue`、`say`、`scene`、`reload_game`、`restart_show`、`stop`。白名單以外一律拒絕並寫進紀錄。每個指令要帶唯一 `cmd_id`，同一個 ID 只執行一次，回執狀態為 `accepted` / `done` / `failed` / `skipped`，並附原因。

- 導播 lease 過期未續：程式自動收回，安全畫面維持，並再次嘗試喚醒（同一個 lease 只一次）。
- 沒有任何人接手：等 `wake_timeout_s`（預設 120 秒）後播 F4 並跳到收尾。
- 每次交接寫入紀錄：時間、原因、前後擁有者。

## 突發事件

| 事件 | 偵測 | 處理 | 會不會叫模型 |
| --- | --- | --- | --- |
| 觀眾提問 | `POST /api/sim/question`（`--sim`）或之後接真實留言來源 | 先播接話句，再呼叫模型一次（3 秒限時、只傳那一則留言、無工具權限）；逾時或失敗就播備援句。同一 `event_id` 不再呼叫 | 是，最多一次（預算在 `budget`） |
| 遊戲卡住 | 遊戲 5 秒沒有任何事件 | 播 F1、F2，請播出頁重開遊戲（等 `reload_timeout_s`）；成功就從開場重來，失敗就喚醒導播（只一次）並等 `wake_timeout_s` | 否 |
| 道具沒反應 | 道具 `timeout_s` 內沒有回執 | 第一次播 G1 並重試，再失敗播 G2 並本場停用該道具 | 否 |

主線因突發事件而凍結，處理完接回。

## 喚醒導播

設定環境變數 `OFFLINE_SHOW_WAKE_CMD` 為 JSON 陣列，例如 `["<喚醒程式>", "<參數>"]`。程式以參數陣列執行（不經 shell），只帶事件 ID（放在環境變數 `OFFLINE_SHOW_EVENT_ID`），**絕不放觀眾留言**。沒設定就照備援流程走，不會失敗。

## 安全

- 伺服器只綁 `127.0.0.1`。每個請求檢查 `Host` 必須是本機；POST 必須帶 `X-Show-Control: 1`，且 `Origin` 若存在必須是本機。跨來源網頁無法在不過預檢的情況下送出這些請求。
- 模擬注入端點（`/api/sim/*`）只有 `--sim` 才開放。
- 安全畫面是純 HTML 計時畫面，不依賴遊戲 iframe 或模型；播出頁每秒送心跳，伺服器記錄心跳中斷超過 1.5 秒的次數（`/api/counters`）。
- 語音檔名經過白名單檢查，只從 `rehearsal-local/voice/` 讀取。

## 語音

每句台詞可以選填 `voice` 欄位（本機檔名，例如 `a01.mp3`）。檔案放在 `rehearsal-local/voice/`，有檔就播，沒檔就靜音，字幕照常。這個程式不產生任何語音，也不呼叫任何語音服務。

目前沒有已授權的語音檔，所以彩排全部是靜音加字幕。

## 音效與特效

- `registry.json` 的 `sfx` 目前全部 `file: null`（無素材），播放時回執 `skipped`，原因「無素材」。
- `props` 目前全部是 `unavailable`（ai-host 畫面沒有特效模組），回執 `skipped`，台詞照常播出。

## 接手演練（c）手動步驟

1. 設定喚醒指令（換成你自己的喚醒程式，參數陣列，不經 shell）：
   `OFFLINE_SHOW_WAKE_CMD='["<喚醒程式>", "<參數>"]'`（PowerShell 用 `$env:OFFLINE_SHOW_WAKE_CMD = '...'`）
2. 啟動錄影與伺服器（一次一場，固定埠讓 CLI 連得上）：
   `python tools/rehearse.py --run c --script rehearsal-local/show-v1-b.json --sim --port 8777 --max-s 420`
   畫面出現「開始演出」後按下，或由錄影工具的流程點擊。
3. 另開一個終端機，設定 `OFFLINE_SHOW_PORT=8777`，觸發「遊戲卡住 + 重開也失敗」：
   `python control.py sim-fault --game-freeze --reload-fail`
   約 5 秒後程式播 F1、請播出頁重開，重開失敗後送出喚醒指令，安全畫面撐著等導播。
4. 導播接手並處理：
   `python control.py take --by director`
   `python control.py sim-fault --clear`（模擬故障解除）
   `python control.py reload_game`
   `python control.py release --to B4`
5. 整理時間戳與安全畫面中斷次數：
   `python tools/c_timeline.py rehearsal-local/runs/c/show.jsonl rehearsal-local/runs/c/result.json`

`tools/c_timeline.py` 會列出觸發、喚醒送出、take、第一個指令、release 的時間，以及安全畫面心跳中斷的次數。錄影存在 `rehearsal-local/runs/c/`。

## 測試

```bash
python tests/test_engine.py    # 流程：假時鐘，28 項
python tests/test_http.py      # HTTP：Host／Origin／標頭、白名單、路徑穿越、--sim 開關
```

測試不會呼叫真模型，也不會連外網。

## 彩排錄影

```bash
python tools/rehearse.py --run a --script rehearsal-local/show-v1.json          # 固定腳本，真實時間
python tools/rehearse.py --run b --script rehearsal-local/show-v1-b.json --sim  # 三種突發事件
```

錄影存到 `rehearsal-local/runs/<run>/`，產出 720p mp4，原始 webm 用完即刪。一次只跑一場。

## 限制

- 只有一個角色（貓耳主持人），沒有換角色流程。
- 目前沒有接真實直播留言來源，觀眾提問只能用模擬注入。
- 遊戲卡住的偵測是「5 秒沒有事件」，不分辨遊戲是否真的凍結；卡住的原因（主執行緒忙碌、真實當機）都會被當成卡住。
- 播出頁需要有硬體加速的瀏覽器，否則幀率太低，錄影會斷。
