# 離線主播程式（offline-show）

照腳本演出的貓耳主持人。看 3D 貪食蛇對戰，依節目腳本講解，遇到三種模擬突發事件會自己處理；處理不了時喚醒外部導播，導播接手後再交還。

- 只聽 `127.0.0.1`，演出中不連任何外部服務，不需要金鑰、不開直播。
- 語音：開演前用 edge-tts（曉伊）一次產好，演出時只播本機檔；缺檔就靜音加字幕（見「語音」）。
- 不改 `widgets/ai-host/` 的行為：遊戲與主持人以引用方式使用（`/shared/...`），沒有複製或修改。唯一的檔案改動是 `widgets/ai-host/web/rig/host.psd` 的 8 個圖層名稱（commit `f87b2ab`，已核准）：像素未動，但預設主持人的眨眼與眉毛動作會跟著改變（見「限制」）。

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
| `tools/rehearse.py` | 彩排錄影：Playwright 開播出頁，由瀏覽器錄下本分頁的畫面與聲音（getDisplayMedia＋MediaRecorder），轉成 1280×720 mp4 |
| `tools/av_sync.py` | 從成品 mp4 量音字同步：以「人聲真正開始」（語音檔峰值 5% 的取樣）為準，對上字幕第一次完整出現的格。定位：開頭法 NCC ≥ 0.9；開頭法未過時，整句多段位置一致且完整性通過才採用。通過條件：應量的句子全部可信、全部在 0.12 秒內、至少 8 句。以檔案開頭計算的數字只供參考。`--voice-dir` 指定這場實際播放的語音資料夾 |
| `tools/voice_trim.py` | 去掉語音檔開頭靜音：人聲起點（峰值 5%）前保留 70 毫秒，寫到 `rehearsal-local/voice-ready/`；原檔 `voice/` 不動 |
| `tools/tree_monitor.py` | 行程與連線監看：要先於錄影啟動，輸出放在 `rehearsal-local/runs/<名稱>.monitor/`（在 `runs/<名稱>` 外面，錄影的同名重跑不會搬走它）。累積記錄整棵子行程樹的外部 TCP 端點（伺服器與其他行程分開列）、行程名稱（早退的也保留）、子行程數；UDP 只能看到有遠端位址的部分，限制寫在 summary.json。根行程不會是監看自己或 venv 啟動器（`pick_root`） |
| `tests/` | 流程測試（假時鐘、假模型、假導播）、HTTP 安全測試、recover 各失敗點、c_timeline 秒數、take 的 ttl 驗證、音字量測的通過規則、連線監看的累積記錄、語音裁切、字幕偵測與通過規則、開錄前不合格的結束碼、重新載入時限、緊急停止、語音中斷保險、換播出頁的規則、比賽狀態與交還、隨機操作、播出頁接線（34 個檔，共 489 項；含以 node 執行的情境） |
| `rehearsal-local/` | 本機產物（節目 JSON、錄影、紀錄、語音檔）。已被 `.gitignore` 排除，不進版控 |

## 安裝（工具用）

播出程式（`server.py`、`show/`、`web/`）只用 Python 標準函式庫。彩排與量測工具另外需要：

```bash
pip install numpy psutil edge-tts
pip install -r requirements-rehearsal.txt   # 鎖定 playwright 1.58.0（見下）
pip install pytest                          # 測試用：python -m pytest tests
python -m playwright install chromium
```

- `numpy`：音字量測（`tools/av_sync.py`）與語音裁切（`tools/voice_trim.py`）。
- `psutil`：連線與行程監看（`tools/tree_monitor.py`）。
- `playwright`：彩排錄影與瀏覽器測試（`tools/rehearse.py`，需要 Chromium）。**鎖定 1.58.0**（`requirements-rehearsal.txt`）：實測 1.66.1 錄出的畫面是 1280×712，底部被切掉。錄影後會檢查實際影格是 1280×720，不對就算失敗。
- `edge-tts`：開演前產語音（`tools/make_voice.py`，會連網，只送出台詞文字）。
- `ffmpeg` 與 `ffprobe` 需在 PATH 上，錄影轉檔與音字量測都用到。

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
python control.py take --by director --ttl 60  # 接手；ttl 5～120 秒，預設 60（lease 存到 rehearsal-local/lease.json，只存 ID）
python control.py goto_cue --cue C2           # 跳到某個 cue；之後 release 沒指定 --to 就從這裡接回
python control.py say --text "現在換我講"       # 60 字以內；等播出頁載入時回 failed，請稍後再說
python control.py scene --scene safe          # main / safe / fallback / ending
python control.py reload_game                 # 重開遊戲，等播出頁回執
python control.py renew                       # 手動續期（其實每個有效指令都會自動續期）
python control.py release --to C1             # 交還，從指定 cue 接回（不指定：有 goto_cue 就從它接回，否則從最後的安全 cue；實際接回哪裡看回執的 resume，規則見「比賽狀態與交還」）
python control.py stop                        # 緊急停止：任何時候、不論誰有控制權都有效
python control.py status | log | handovers
```

白名單：`take`、`renew`、`release`、`goto_cue`、`say`、`scene`、`reload_game`、`restart_show`、`stop`。白名單以外一律拒絕並寫進紀錄（`pause`、`resume` 已移除，因為在導播控制時主線本來就不前進，沒有實際作用）。每個指令要帶唯一 `cmd_id`，同一個 ID 只執行一次，回執狀態為 `accepted` / `done` / `failed` / `skipped`，並附原因。

- lease 續期：每個通過檢查的導播指令都會把 lease 重新計算到 `ttl` 秒後，所以導播每步幾秒也不會掉線。
- `restart_show`：回到開頭重來。比賽狀態、賽果、已播過的紀錄、自動重開次數一併清掉，最後的安全 cue 重設成第一句；仍由導播控制，之後 `release` 沒有指定位置就從第一句開始。
- 導播 lease 過期未續：程式自動收回，換成備援畫面，進入等導播並喚醒一次（代號 `lease-N`）。每次過期都是新的一次等待，都會喚醒。
- 沒有任何人接手：等 `wake_timeout_s`（預設 120 秒）後播 F4（在備援畫面上播），再跳到收尾。
- 每次交接寫入紀錄：時間、原因、前後擁有者。
- 控制 CLI 的端到端測試（`tests/test_control_cli.py`）用真的子行程跑完 take → renew → scene → say → reload_game → release，再 take → stop。

### 值班：watch 與 recover

導播開演前就可以在背景值班，不用等事件發生才開始找指令。

```bash
python control.py watch [--timeout 7000]          # 只觀察、不 take；需要導播時印出摘要並結束
python control.py recover --by director [--to C]  # 接手 → reload_game → goto_cue → release；任一步失敗就停下
```

- `watch`：每 0.5 秒讀一次狀態並送心跳（`POST /api/watch`）。進入 `waiting_director` 時印出精簡 JSON（事件 ID、場景、cue、最後安全 cue、故障旗標、最近幾筆相關紀錄、已等待秒數）並以結束碼 0 結束。結束碼：0 需要導播、2 節目正常結束、3 緊急停止、4 逾時、5 連不上伺服器（伺服器啟動前最多等 120 秒）。播出頁關掉或重新整理時印一行 `page_gone`（「播出頁已離開，等新頁」），每次換頁一次，不結束、不需要接手。`watch` 只觀察，**不會自動 take**；輸出只含白名單欄位，不含觀眾留言原文。
- `recover`：已持有有效 lease 就略過 take；reload_game 要等播出頁回執，失敗會自動再試一次；重試前若播出頁還沒載入完成（`/api/state` 的 `page.loaded`），先等它，最多 30 秒；沒給 `--to` 就用比賽開始的 cue（`start_cue`）；但賽果已出就不指定位置，由引擎從還沒播過的結算句接回，不重打一場（要重打就明確給 `--to` 開賽點）。途中讀不到伺服器狀態時最多再試 5 秒，仍讀不到就停下：不當成已載入，也不用掉最後一次重試。每一步印出回執與耗時，最後的摘要寫實際接回哪裡（`resume`、`resume_note`）。任一步失敗就停下，保留 lease 與備援畫面，回傳非零結束碼，**不會 release**。不會自動清除模擬故障。
- 值班登記：有人值班時，突發事件的喚醒交給 watch（紀錄 `wake` 的 `method` 為 `watch`）。外部喚醒指令只在兩種情況執行（`method` 為 `external`）：值班心跳中斷超過 3 秒（或根本沒有值班），或 watch 已通知後 20 秒內沒有人接手。每次等導播的喚醒最多一次。
- 假導播值班版：`python tools/fake_director.py --standby`（`rehearse.py --standby` 會自動啟動）。watch 結束後清除模擬故障並跑 `recover`。

## 突發事件

| 事件 | 偵測 | 處理 | 會不會叫模型 |
| --- | --- | --- | --- |
| 觀眾提問 | `POST /api/sim/question`（`--sim`）或之後接真實留言來源 | 先播接話句，再問模型一次（3 秒限時、只傳那一則留言、無工具權限）；逾時或失敗就播備援句。同一 `event_id` 不再呼叫 | 是，最多一次（預算在 `budget`）。只有帶 `--model-session` 才會啟動常駐模型程序 |
| 遊戲卡住 | 遊戲 5 秒沒有前進（播出頁每秒回報一次「遊戲更新有前進」，遊戲丟例外或凍住就不送） | 切到備援畫面（主持人與字幕，遊戲藏起來），播 F1、F2，請播出頁重開遊戲（等 `reload_timeout_s`，預設 14 秒，見「重新載入時限」）；同一段比賽最多自動重開 2 次，第 3 次卡住停在備援並通知導播、不再重開（導播 release 才歸零，`RELOAD_CAP`；劇本只能有一個開賽點，多個會拒絕啟動）；成功就從開賽點重來，失敗就喚醒導播（只一次）並等 `wake_timeout_s`，等候期間仍是備援畫面；等導播時若腳本有 `sudden.game_stall.idle`，F1、F2 之後輪播待機台詞（12 句一輪不重複、每句隔 3～5 秒，接手／交還／stop 立刻切掉） | 否 |
| 道具沒反應 | 道具 `timeout_s` 內沒有回執 | 第一次播 G1 並重試，再失敗播 G2 並本場停用該道具 | 否 |

主線因突發事件而凍結，處理完接回。

### 觀眾提問用的常駐模型程序

- 只有啟動伺服器時帶 `--model-session` 才會啟動 `claude` 常駐程序（stream-json，做法與 ai-host 相同），啟動時**不送任何暖場訊息**。固定腳本（彩排 a）不帶這個旗標，因此不啟動任何模型程序。
- 每題限時 3 秒；逾時後晚到的回覆會被丟掉，不會配到下一題。
- 每次回答的實際秒數寫在紀錄的 `model_done`（欄位 `sec`、`limit_s`）。
- `python tools/probe_model.py --questions N --idle S`：獨立量測（會用掉真模型呼叫，只在量測時手動跑），結果寫到 `rehearsal-local/probe-model.json`。

### 遊戲觸發的 cue（C5）

（以下是沒有人接手的演出；交還到進行中的比賽時，見「比賽狀態與交還」。）`cue` 可以設定 `on_game`（目前只支援 `tenSeconds`，即遊戲剩最後十秒）。這種 cue 不靠時間播，而是等遊戲事件；`time` 是最早可以播的時間，`by` 是最晚等到第幾秒（預設 30 秒，之後跳過）。`when: {"tie": true|false}` 依同分與否挑版本；同一時間點的兄弟分支只會播一個。

播出頁在 `tenSeconds` 時會算出同分與否（兩位玩家分數相同），送給伺服器。

## 播出頁：只認一個

- 每個頁面載入時產生一個代號，每個請求都帶著。伺服器只採用目前播出頁的心跳、遊戲事件、開始、語音回報與回執，其餘（預覽頁、舊頁、沒帶代號）一律 409 不採用。
- 先到先得：沒有播出頁時，第一個登記的頁面成為播出頁。之後開的頁面是預覽頁，畫面寫「已有另一個播出頁，這一頁不播出」，不載入遊戲與主持人、不出聲、沒有開始鈕。
- 被拒的新頁先顯示「等待原播出頁離開……」，每秒重試登記，沒有固定的重試秒數：原播出頁之後又送過心跳（代表還活著），這頁就停止重試、變成預覽頁，要關掉另一頁再重新整理才會播出；原播出頁一直沒有心跳，就繼續等到它逾時，自動接手。伺服器暫時連不上時也會繼續重試。
- 讓位：舊頁關閉或重新整理時送出讓位（keepalive）。若沒有收到讓位，前景頁 5 秒沒心跳、背景頁 75 秒沒心跳就視為離開，新頁可以登記。
- 載入中的寬限：頁面還在載入（遊戲、人物、語音尚未都就緒）時，前景頁 30 秒沒心跳才視為離開；載入完成後心跳帶上「已載入」，之後回到前景 5 秒（與節目是否已開演無關，節目中重新整理也一樣）。背景仍是 75 秒。重新整理是新的頁面載入，重新從載入中開始。
- 「載入完成」只看遊戲、人物、語音三者都就緒，不看目前場景：備援畫面不算載入完成。語音缺檔算「已處理完」，不會因為缺幾句就永遠載入不完。
- 換成新的播出頁後，背景狀態以新頁為準。切到背景／回到前景的事件與每秒心跳更新的是同一份狀態；比較早送出、卻比較晚到的心跳不會蓋掉較新的狀態，也不算頁面還活著的證明。
- 頁面送來的每個請求，「檢查是不是目前的播出頁」與「套用到引擎」在同一把鎖內完成，換頁不會插進中間。
- 表情與嘴型的頻道只有播出頁在送；失去資格就停止並關閉，預覽頁完全不送。
- 伺服器重新啟動後，舊頁面不再是播出頁，會停下並顯示「播出已換到另一頁，請重新整理」。

### 換播出頁的規則

重新整理、關掉再開、或前一頁當掉換新的一頁，都走引擎的同一個入口（`show/engine.py` 的 `page_change`）。

共通：

- 舊頁讓位時就進入「等播出頁」，直到新頁回報載入完成。沒有讓位就消失的頁面，在新頁登記時才進入。
- 等播出頁期間：節目時間停住，不送新台詞、開賽、待機台詞，不算沉默、不判卡住，觀眾提問跳過。
- 新頁登記時清掉舊的待送指令，只送「目前場景」（已停止時加上停止指令）。舊字幕、舊語音、舊開賽、舊重開一律不重播；序號繼續往上。
- 標題卡的字由伺服器隨場景一起給（`title`），新頁不自己猜：賽後（結算、片尾台詞、收尾）是「比賽結束」；比賽中換頁、等新頁重新開賽時是「比賽暫停中，請稍候」；還沒開過賽時不帶，照舊是「比賽即將開始」。沒換過頁、導播也沒接手過的節目不帶 `title`。
- 等播出頁期間導播用 `say`：回執是 `failed`，原因「播出頁還沒載入完成，請稍後再說」，不送出字幕。
- 舊頁還沒回的道具回執直接取消，不算道具失敗。
- 時限 30 秒（`PAGE_LOAD_MAX_S`，節目進行中、由程式控制時才算）：新頁在前景這麼久還沒載入完成，或舊頁讓位後照實際時間 30 秒沒有新頁登記，就進入等導播，喚醒一次，代號 `page-N`。新頁登記時、以及導播在這段期間交還時，重新給 30 秒；新頁在背景時不算這 30 秒，照背景 120 秒的規則。反覆換頁、每一頁都還沒載入完成就又換掉時，另外看距離上次正常播出多久：超過 `wake_timeout_s`（預設 120 秒）就進入等導播並喚醒一次，不計入自動重開次數。人物或遊戲真的載入失敗也走這個時限。還沒開演、已停止、收尾中不喚醒；已經在等導播或導播控制中不重複喚醒。
- 換頁不增加、也不清除自動重開次數。每次換頁記一筆 `page_swap`（另有 `page_wait`、`page_ready` 記等待的開始與結束）。

| 換頁當下 | 新頁載入完成後 |
| --- | --- |
| 還沒開演 | 照舊，出現開始鈕 |
| 演出中，還沒開賽或已賽完（含結算、片尾台詞） | 被切斷的那句不補講，從下一句接著演，節目時間從停住的地方繼續。不跳到開賽點，不從頭重播，賽後不再開一場 |
| 演出中，比賽進行中 | 回到開賽點重新開始：從開賽點那句起，台詞、比賽、節目時間三者對上，倒數與結算照新的一場各播一次；開賽點之前的字幕、語音，以及舊的一場排隊中的台詞都不再出現。一次換頁只開賽一次 |
| 正在回答觀眾提問 | 這次提問結束，不再補答；比賽進行中就照上一列 |
| 程式自己處理卡住（備援台詞、重開中、重開完成） | 新頁本身就是新的遊戲：結束這次卡住處理，回到開賽點 |
| 等導播 | 只恢復目前場景，待機台詞接著輪播；仍等導播，不重複喚醒，等待期限不延長 |
| 導播控制中 | 只恢復目前場景，控制權不變；進行中的 `reload_game` 回報失敗，原因「播出頁已更換」 |
| 已停止 | 新頁也是停止狀態：不出聲、不開賽 |
| 收尾中（結束畫面） | 只恢復結束場景，不補講 |

- 為什麼「程式處理卡住」會自己開賽、「等導播」不會：程式處理卡住這段流程，本來重開完就會自動回到開賽點開賽，新頁等於已經重開完，所以接著走完同一段流程。等導播、導播控制中則是已經把決定權交出去，換頁不能替導播決定開賽，維持原狀，等導播交還。
- 新頁已載入但沒能開賽：新比賽收到 `start` 之前不算 5 秒沉默，但仍照 20 秒上限（`START_WAIT_S`）判定卡住，不會一直等。
- 開賽指令比遊戲早到時，播出頁先記著，等遊戲可用再開賽。
- 等導播的期限在等播出頁期間到了：先記一筆 `giveup_due`，收尾台詞等新頁載入完成那一刻才送，只送一次。這段期間導播仍可接手，`stop` 也能結束；一直沒有新頁就停在那裡。
- 導播在換頁前後交還控制權時從哪裡接回，見「比賽狀態與交還」。

## 比賽狀態與交還

這一場比賽進行到哪裡，引擎只記一個狀態（`/api/state` 的 `match.stage`），也只在一個地方改（`show/engine.py` 的 `_set_stage`，每次改變記一筆 `match_stage`）：`none` 還沒開過、`starting` 已送出開賽但還沒收到 `start`、`playing` 進行中、`over` 已分出勝負（有賽果）、`lost` 已作廢（頁面上可能還在跑，但節目不再理它）。

| 發生什麼 | 比賽狀態 |
| --- | --- |
| 送出 `start_match` | → `starting`；這一場「已播過」的紀錄重新開始 |
| 收到 `start` | `starting` → `playing`。`lost` 時只收一種：接手當下開賽已經送出、只是通知晚到的那一場。其他情況忽略 |
| 收到 `matchEnd` | `playing` → `over`，記下賽果。其他狀態忽略，記一筆 `game_ignored` |
| 導播接手 | `starting` → `lost`（頁面會作廢等待中的開賽）；`playing`、`over` 不變 |
| 送出重開遊戲、判定卡住 | `starting`、`playing` → `lost`；`over` 不變，賽果留著。重開的回執不改狀態：回執到之前又送出的開賽，頁面會等重開完成才開，仍然有效 |
| 換播出頁 | `starting`、`playing` → `lost`，程式控制時回到開賽點；`over` 不變 |
| 等不到導播而收尾、緊急停止 | `starting`、`playing` → `lost`；`over` 不變 |
| `restart_show` | → `none` |

交還（`release`）時，接回點＝`--to`，沒給就是最後一次 `goto_cue`，再沒有就是最後的安全 cue：

| 接回點 | 比賽狀態 | 從哪裡接回 |
| --- | --- | --- |
| 開賽點之後、最後一句結算之前（含） | `playing` | 就從那裡接回，比賽不重開；台詞跟上比賽進度（見下） |
| 同上 | `none`、`starting`、`lost` | 改從開賽點接回，重新開一場；回執寫明原因 |
| 同上，或沒有指定而算出來在開賽點之前 | `over` | 不重開、賽果留著。明確指定某一句結算就從那句接；其他從第一句還沒播過的結算接，被切斷的那句不補講；結算都播完就接片尾 |
| 開賽點或更前面（明確指定） | 任何 | 進行中的那一場與賽果作廢（`lost`；還沒開過就維持 `none`），走到開賽點時開新的一場。要重打一場就用這個 |
| 片尾 | 任何 | 就從那裡接回；進行中的那一場作廢，賽果留著 |

- 程式在開賽點之後、最後一句結算之前演出時，狀態一定是 `starting`、`playing`、`over` 其中之一。`starting` 等 20 秒（`START_WAIT_S`）、`playing` 沉默 5 秒（`stall_s`）就判定卡住，交還之後也一樣照看；沉默、背景 120 秒、等新頁 30 秒都從交還那一刻重算。
- 結算要講哪個分支（誰贏、平手、差距）照留著的賽果挑，每一句在同一場最多播一次；有沒有播過看實際播出的紀錄，不看節目時間。導播用 `--to` 或 `goto_cue` 指定重播的那一句不算。
- 交還到進行中的比賽，台詞跟著比賽走：收到最後十秒就播倒數，收到比賽結束就進結算；在那之前還沒播的比賽中台詞已經過時，跳過並記 `cue_skipped`。倒數會一直等到比賽給訊號，不會 30 秒就跳過；最後十秒若在接手期間就過了，交還後不會補講倒數。沒有人接手的演出、以及交還之後新開的一場，照平常的節目時間。
- 導播接手過之後，場景指令多帶 `title` 與 `game`（要不要露出遊戲）：`live` 進行中的那一場（切過備援再交還，會重新露出）、`result` 賽後畫面、`off` 不露出也不出聲（備援、安全畫面，以及沒有進行中的比賽；等新的一場開賽才照平常流程露出）。沒有人接手過的演出不帶這些欄位，指令和以前完全相同。

## 喚醒導播

每次進入等導播都是新的一次等待，喚醒剛好一次；導播接手、緊急停止、等不到而收尾，就結束這次等待。之後再出事是下一次等待，會再喚醒，代號不重複。代號看得出原因：`stall-N-cue`（遊戲卡住）、`page-N`（播出頁沒載入完成）、`hidden-N`（播出頁在背景太久）、`halt-N`（計時連續失敗）、`lease-N`（導播 lease 過期）。等待期間又出別的錯，只換成安全畫面，不重複喚醒，期限也不延長。已停止、已收尾之後計時再失敗只留紀錄，不喚醒；同一種錯誤連續發生只記第一筆與判定失敗的那一筆。

兩種通知要分開：**喚醒**（`OFFLINE_SHOW_WAKE_CMD`）只用在真的需要接手（卡住且沒有值班），會啟動導播接手流程；**提醒**（`OFFLINE_SHOW_NOTIFY_CMD`，選填）只在播出頁切到背景時送一次，不接手、不重開，沒設定就只寫入紀錄。背景提醒不會呼叫喚醒指令；假導播收到 `background-` 開頭的事件也只記錄、不接手。

（值班中有人接手時不會用到這裡，見「值班：watch 與 recover」。）設定環境變數 `OFFLINE_SHOW_WAKE_CMD` 為 JSON 陣列，例如 `["<喚醒程式>", "<參數>"]`。程式以參數陣列執行（不經 shell），只帶事件 ID（放在環境變數 `OFFLINE_SHOW_EVENT_ID`），**絕不放觀眾留言**。沒設定就照備援流程走，不會失敗。

- 播出頁切到背景時，只做兩件事：寫入紀錄；若設定了提醒指令（`OFFLINE_SHOW_NOTIFY_CMD`，選填）就送一次提醒。提醒不接手、不切場景、不重開。
- 比賽進行中，播出頁在背景時節目時間停住，回前景再繼續（開賽前與賽後照走）；比賽中背景超過 120 秒，就進入等導播並喚醒一次（事件代號是 `hidden-N`，不是 `background-` 開頭）。
- 正式環境不設提醒指令。值班時看 `watch` 的輸出就會知道播出頁在背景。**沒有人看 watch、也沒設提醒指令時，背景 120 秒內不會有人知道；120 秒後才進入等導播並喚醒。**
- 假導播收到 `background-` 開頭的事件只記錄、不接手，作為第二道防線。

## 安全

- 伺服器只綁 `127.0.0.1`。每個請求檢查 `Host` 必須是本機；POST 必須帶 `X-Show-Control: 1`，且 `Origin` 若存在必須是本機。跨來源網頁無法在不過預檢的情況下送出這些請求。
- 只看標頭就拒絕的 POST（403，或 `Content-Length` 不對、超過 8192 的 400）：回應後關連線，關之前最多再讀掉 64 KB、最多 1 秒的剩餘內容，用戶端才一定收得到回應，沒讀的內容也不會被當成下一個請求。
- 模擬注入端點（`/api/sim/*`）只有 `--sim` 才開放。
- 安全畫面是純 HTML 計時畫面，不依賴遊戲 iframe 或模型；播出頁每秒送心跳，伺服器記錄心跳中斷超過 1.5 秒的次數（`/api/counters`）。
- 語音檔名經過白名單檢查，只從 `rehearsal-local/voice-ready/`（或 `OFFLINE_SHOW_VOICE_DIR`）讀取。`--voice` 找不到 `manifest.json` 時會印出警告，並且全部靜音（只出字幕）。

## 語音

每句台詞可以選填 `voice` 欄位（本機檔名，例如 `v0123abc….mp3`）。檔案放在 `rehearsal-local/voice-ready/`（裁掉開頭靜音後的播出檔），有檔就播，沒檔就靜音，字幕照常。播出程式（`server.py`、`show/`、`web/`）不產生語音，也不呼叫任何語音服務；演出中只讀本機檔案。

語音分兩步：

1. **開演前產檔（會連網）**：`python tools/make_voice.py <節目 JSON> ...`。這個工具用 edge-tts 的 `zh-CN-XiaoyiNeural`（曉伊），語速、音高沿用 `widgets/ai-host/server.py` 的 calm（+7%、+0Hz）。送出的只有台詞文字。每句最多重試 3 次，仍失敗就停止並印出原因，不會換成其他聲音。放不下的句子才加快語速（+20%、+35%），仍放不下就列出、不改台詞。產生的檔案與 `manifest.json`、`voice-report.json`、`produce-log.json` 在 `rehearsal-local/voice/`（原檔）；`tools/voice_trim.py` 裁切後的播出檔在 `voice-ready/`。都不進版控。
2. **演出（不連網）**：`--voice` 讓伺服器載入 `manifest.json`；播出頁只播本機檔，回報每句的開始、結束、被切掉的時間（`voice` 紀錄）。缺檔就靜音加字幕並記錄，不臨時連線補產。

授權：edge-tts 是非官方介面，曉伊能否用於公開或營利直播尚未確認。這次只用於本機彩排；開播前要由主人決定。

彩排影片的聲音與畫面由瀏覽器擷取本分頁得到（見下段），不再用 `adelay` 依播放紀錄後製混入。`tools/check_audio.py` 產生驗證數字（音訊串流、volumedetect、silencedetect、音字同步）。
錄影改用瀏覽器內建擷取（見下段）：畫面與聲音在同一個檔、同一個時鐘，時間軸不再需要同步標記或兩點線性對應。先前的 CDP 逐格錄影與洋紅色同步標記已移除（播出頁的 `window.__mark()` 仍在，但錄影不再呼叫，不會進影片）。

## 音效與特效

- `registry.json` 的 `sfx` 目前全部 `file: null`（無素材），播放時回執 `skipped`，原因「無素材」。
- `props` 目前全部是 `unavailable`（ai-host 畫面沒有特效模組），回執 `skipped`，台詞照常播出。

## 接手演練（c）

目標：遊戲卡住，重開也失敗 → 程式通知導播 → 導播接手、清除故障、重開、交還 → 節目演到結尾。

### 主要做法：watch 值班，recover 接手

1. 設定外部喚醒指令（換成你自己的喚醒程式，參數陣列，不經 shell）。只有值班心跳中斷或通知後 20 秒無人接手才會執行，程式只放事件 ID 在環境變數 `OFFLINE_SHOW_EVENT_ID`，不會放觀眾留言。沒設定就照備援流程走，不會失敗：
   `OFFLINE_SHOW_WAKE_CMD='["<喚醒程式>", "<參數>"]'`（PowerShell 用 `$env:OFFLINE_SHOW_WAKE_CMD = '...'`）
2. 啟動伺服器與錄影（一次一場，固定埠讓 CLI 連得上）。`--plan c` 會在第 40 秒注入「遊戲凍結 + 重開失敗」，之後故障由導播自己清除：
   `python tools/rehearse.py --run <名稱> --plan c --script rehearsal-local/show-v1.json --sim --port 8777 --max-s 420`
   錄影端會自動開始演出（按鈕只在主持人與遊戲都載入後才出現）。
3. 導播在開演前就開始值班，另開一個終端機，設定 `OFFLINE_SHOW_PORT=8777`：
   `python control.py watch --timeout 7000`
   等它印出 `waiting_director` 的 JSON 並以結束碼 0 結束（異常時備援畫面已在播）。
4. 接手：
   `python control.py recover --by director`（預設回到比賽開始的 cue；賽果已出就接著講結算；要指定用 `--to <cue>`）
   它依序：取得 lease（已持有就略過）→ `reload_game` 等回執 → `goto_cue` → `release`，每步印出回執與耗時。任一步失敗就停下，保留 lease 與備援畫面，回傳非零結束碼，**不會 release，也不會自動清除模擬故障**。
5. 整理時間戳與秒數（順序不對會以非零結束碼結束）：
   `python tools/c_timeline.py rehearsal-local/runs/<名稱>/show.jsonl rehearsal-local/runs/<名稱>/result.json`
   秒數有三行：「發現異常 → take」（從遊戲沉默觸發算）、「通知 → take」（從程式通知導播算）、「take → release」，並標明喚醒方式（watch 或 external）。

任何時候要緊急停止：`python control.py stop`。

### 備援：手動五步

若 `watch` 或 `recover` 不能用（例如指令出錯），照下面手動做。不需要續期：每個有效指令都會自動續期；若中途停住超過 `--ttl` 秒，程式會自動收回並再喚醒一次。

1. 等程式喚醒導播（畫面是備援畫面：主持人與字幕；F1、F2 播完後重開失敗，之後等導播）。另開一個終端機，設定 `OFFLINE_SHOW_PORT=8777`：
   `python control.py take --by director --ttl 60`
   `python control.py sim-fault --clear`（模擬故障解除）
   `python control.py reload_game`
   `python control.py goto_cue --cue B4`（從 B4 重新開始比賽）
   `python control.py release`（沒指定 `--to`，從 goto_cue 的 B4 接回）
2. 緊急停止：`python control.py stop`。
3. 整理時間戳與順序檢查：同上方第 5 步。

`tools/c_timeline.py` 列出：觸發、備援畫面、重開失敗、喚醒送出、take、第一個指令、reload 完成、goto、release、比賽重新開始、結尾，並檢查順序。自動化的假導播流程見 `tools/fake_director.py`（只透過本機 `control.py`，紀錄寫到 `OFFLINE_SHOW_DIRECTOR_LOG`）；`python tools/rehearse.py --run c-dry --plan c --sim --wake-cmd '[...,"tools/fake_director.py"]'` 會用它跑一次（輸出在 `rehearsal-local/runs/c-dry/`）。

## 緊急停止與安全畫面

遊戲與語音在不同情況下的處理（`web/player.js`，聲音靠 ai-host 的 `snake.html` 提供的每個 AudioContext 音量）：

| 情況 | 遊戲 | 遊戲聲音 | 主持人語音與字幕 |
| --- | --- | --- | --- |
| 導播或程式切到安全畫面（`scene safe`，含連續出錯自動切） | 在背景照跑（不暫停，避免誤報卡住） | 靜音 | 照常 |
| 備援畫面（`scene fallback`，或遊戲卡住時） | 在背景照跑 | 靜音（看不到的遊戲不出聲） | 照常 |
| 緊急停止（`stop`） | 停下，不再更新、不再送事件 | 靜音 | 全部停止，之後不再有新聲音 |
| 切回比賽畫面（`scene main`，遊戲已露出） | 照常 | 恢復 | 照常 |
| 導播手動切備援後再切回比賽畫面（`scene main` 或交還） | 比賽在背景照跑；那一場還在進行就重新露出 | 露出後恢復 | 照常 |
| 交還到開賽點之前，或那一場已作廢 | 舊的一場不露出，走到開賽點才開新的一場 | 靜音，新的一場露出後恢復 | 照常 |

緊急停止後的復原（已實際走過）：

1. 在 `server.py` 的終端機按 Ctrl+C，停止伺服器。
2. 用同樣的參數重新啟動 `server.py`（`--script`、`--log`、`--voice`）。
3. 在播出頁重新整理（F5），回到開始按鈕，再按開始。

只重啟伺服器不夠：舊頁面不再是播出頁，會停下並顯示「播出已換到另一頁，請重新整理」。只重新整理也不夠：伺服器的狀態仍是 `stopped`，新頁也會是停止狀態，沒有開始鈕，接手會被拒絕（「已緊急停止」）。

## 重新載入時限

三個時限必須是「播出頁 < 伺服器 < 導播」。`show/engine.py` 啟動時會檢查腳本的值落在中間，不符合就拒絕啟動。

| 層級 | 限制 | 值 | 來源 |
| --- | --- | --- | --- |
| 播出頁（說話閘門） | 說話最長 6 秒、清字幕保險 1 秒、載入 3 秒、畫面順暢 1 秒 | 最長 11 秒 | `web/reloadgate.js` 的 `LIMITS` |
| 伺服器等播出頁回執 | 腳本 `game_stall.reload_timeout_s`（沒寫就用預設） | 14 秒 | `RELOAD_WAIT_DEFAULT_S`；範例腳本 14 秒，本機節目腳本 20 秒 |
| 導播指令逾時（最後保險） | `cmd_timeout` | 30 秒 | `CMD_TIMEOUT_DEFAULT_S` |

測試：`tests/test_timeouts_stop.py`（用 node 讀播出頁的數字，對照伺服器、範例腳本與本段的表）。

## 開錄前環境檢查與結束碼（彩排錄影）

- 開錄前：播出頁待機 10 秒，最近這段的每秒畫面更新次數要至少 55 次才錄。不合格就不錄影（不產生 webm、mp4），結束碼 3，`result.json` 寫明 `env_precheck_hz`、`run_status: env_failed`。
- 錄影中：整場的平均每秒更新低於 55 次，標為 `env_degraded`，結束碼 3，這一場不能當合格證據。
- 錄影後：影格必須是 1280×720；語音全部失敗（沒有任何一句播出）不算成功。
- 同名重跑：舊資料夾先改名為 `<名稱>.old-時間` 保留，不刪、不混用。

| 結束碼 | 意思 |
| --- | --- |
| 0 | 合格（`run_status: ok`） |
| 1 | 失敗：流程缺項、中途停止、`run_error`、沒有 mp4、影格尺寸不是 1280×720、語音全部失敗、錄影不可信 |
| 2 | 刻意測失敗（`--expect-failure`），且真的失敗 |
| 3 | 環境：開錄前不合格（未錄影），或錄影中變差 |

測試：`tests/test_rehearse_guards.py`（開錄前不合格走真的 `__main__` 路徑，結束碼 3 且寫出 `result.json`）、`tests/test_rehearse_exit.py`。

## 語音的保險

每句語音最長等「語音長度加 1 秒」，就算結束：onended 沒來（音訊被中斷）也不會讓後面的語音與字幕全部停住。結束時停掉來源，恢復後不會把舊句子補播出來與新句子重疊。紀錄的 phase 是 `guard`（與 `cut` 一樣以紀錄時間計長度）。

## 測試

```bash
python tests/test_background_handback.py  # 背景分頁（不算沉默、不重開、通知一次、回前景從零算、背景超過導播逾時才等導播）；同一段比賽自動重開最多 2 次；交還後等 game_start 才算 5 秒、等開賽時限 20 秒；show.jsonl 寫入同一把鎖（多執行緒無壞行）；頁面狀態以心跳校正、回到前景時等開賽計時重算、背景只提醒不喚醒、假導播不接背景提醒、劇本兩個開賽點擋下、只認一個播出頁、背景時節目時間停住、未送重開的卡住在背景時等回前景，35 項
python tests/test_rehearse_fixes.py    # 語音缺檔進 voice_lines_failed（全部缺檔結束碼 1、只缺幾句列出檔名）；show.jsonl 壞行（含缺少 kind 的物件）跳過並記數量；語音時間軸的字幕時間（新舊紀錄都讀得到、同一個檔播兩次不拿錯），10 項
python tests/test_runner_wiring.py     # 測試入口：每個測試檔的 unittest.main() 都在檔尾；直接執行 test_take.py、test_tree_monitor.py 會跑到全部類別，4 項
python tests/test_engine.py          # 流程：假時鐘（含值班喚醒規則、領先易主、C5、備援台詞必填、計時失敗進安全畫面、到期先處理、每場一筆 game_start、導播重開到伺服器時限才失敗），58 項
python tests/test_page_swap.py       # 換播出頁的規則：規則表每一列、等播出頁期間停住、只給目前場景、30 秒上限、交還時頁面上沒有比賽；身分檢查與套用同一把鎖、換頁時舊請求晚到、可見性事件與心跳先後、被拒代號不累積、混合負載不死鎖；標題卡、等播出頁時 `say` 回失敗、交還到結算台詞、晚到的心跳不算活著，57 項
python tests/test_handback.py         # 比賽狀態與交還：規則表每一格、交還後再壞掉或換頁、每次等導播都喚醒一次、台詞跟上比賽、賽後接著講結算、要不要露出遊戲（假播出頁 fakepage.py），52 項
python tests/test_random_ops.py       # 隨機操作：固定種子混合導播指令與播出頁狀況，每一步檢查恆真條件，停手 10 分鐘內必須到片尾、停止或在等導播且喚醒過；約 400 組、約 5 秒。大量跑：python tests/random_ops.py . <起始種子> <幾組>
python tests/test_plain_show.py       # 沒有導播接手的演出，送給播出頁的指令和提交 cf9725c 完全相同（60 組固定輸入），1 項
python tests/test_page_player.py     # 播出頁接線（node 跑真的 web/player.js，假 DOM）：兩頁的表情頻道、失去資格關閉頻道、開賽指令比遊戲早到、載入完成的判斷、停止狀態的新頁、標題卡、字幕排隊、交還後要不要露出遊戲，1 項（17 個情境）
python tests/test_http.py            # HTTP：Host／Origin／標頭、白名單、路徑穿越、--sim 開關、計數欄位、/lead.js、/api/voices、/api/watch、Content-Length／seq／ms 型別錯誤回 400、播出頁代號（先到先得、預覽頁與舊頁 409、讓位、逾時、載入中寬限 30 秒與已載入後 5 秒）、拒絕請求時內容晚到仍收得到回應且不影響連線，38 項
python tests/test_control_cli.py     # 端到端：真的伺服器與 control.py 子行程，take → renew → scene → say → reload_game → release → take → stop；伺服器沒開時 status 只印一行錯誤；測試開到一半失敗或被強制結束都不留下 server.py，5 項
python tests/test_watch_recover.py   # 值班：watch 各結束碼（假回應）、watch 不 take、真的子行程 watch → recover（約 30 秒）；背景時 watch 只回報一次 page_background、不接手；播出頁離開時每次換頁回報一次 page_gone，12 項
python tests/test_lead.py            # 領先易主的判斷（web/lead.js）用 node 執行；沒有 node 就跳過
python tests/test_c_timeline.py      # c_timeline 的三個秒數（發現異常 → take、通知 → take、take → release），固定假紀錄，2 項
python tests/test_recover.py         # recover 替身測試：畫面預先檢查、take／reload_game／goto_cue／release 各失敗點都停下、不 release、保留 lease；重試前等播出頁載入完成（最多 30 秒）；賽果已出不重打、摘要寫實際接回哪裡、讀不到狀態不當成已載入，22 項
python tests/test_take.py            # take 的 ttl：無效請求不改任何狀態（不清 held、不讓舊 lease 過期）；並跑到 TakeClearsQueuedSpeechTests
python tests/test_timeouts_stop.py  # 重新載入時限的大小關係（播出頁 < 伺服器 < 導播，腳本與 README 一致）；導播重開到伺服器時限才失敗；緊急停止送 stop 給播出頁
python tests/test_rehearse_guards.py  # 開錄前不合格走真的 __main__（結束碼 3、寫 result.json）；影格尺寸 1280×720；語音全部失敗；同名重跑改名保留；playwright 鎖 1.58.0
python tests/test_runner_wiring.py  # 直接執行的測試檔會跑到所有測試類別
python tests/test_av_sync.py         # 音字量測：未配對、超出 0.12 秒、句數不足都判未過；零能量與低 NCC 不採用；空片段與 ffmpeg 逾時也有測試，11 項
python tests/test_tree_monitor.py    # 連線監看：伺服器早退後仍保留外部端點與行程名稱；UDP 沒有遠端位址時寫明限制；查詢失敗不當成根行程結束；根行程不會是監看自己或 venv 啟動器，13 項
python tests/test_idle.py            # 備援待機台詞：F1、F2 後才輪播、12 句一輪不重複、每句隔 3～5 秒、take／release／stop 立刻切掉、沒有欄位時不變、欄位錯誤擋下，14 項
python tests/test_playstate.py       # 接線（alive 只在畫面前進時送、停止後遊戲凍住、停止後靜音的三處，各自改壞都會失敗；背景回報、開始時 resume 限時、立即字幕照長度）與開賽作廢（web/playstate.js）：重開中的開賽、700 毫秒計時、reload_game／緊急停止／備援或安全畫面／接手／重開失敗都作廢；遊戲前進計數（web/gameprogress.js）：update 或 render 丟例外、context 遺失都不前進；接線與接手送 takeover、停止後不出字幕、只靠 alive 延長沉默時間，18 項（含 node 情境）
python tests/test_rehearse_audio.py  # 錄影聲音設定：回音消除、降噪、自動增益必須明確為 false，實際值不符就不通過（不開瀏覽器），7 項
```

流程、HTTP 與換頁的測試不呼叫真模型、不連外網。端到端測試只連本機 127.0.0.1，lease 檔放在暫存資料夾。測試檔可以平行執行（各檔直接 `python tests/test_*.py`，或 `python -m pytest tests`，不要只打 `python -m pytest`，那會連 `rehearsal-local/analysis/out` 底下的舊副本一起收集）；node 情境檔直接 `node tests/<名稱>_scenario.js web/<模組>.js`，需要帶 `web/*.js` 的路徑。

## 彩排錄影

```bash
python tools/make_voice.py rehearsal-local/show-v1.json rehearsal-local/show-v1-b.json   # 開演前產檔（會連網，只送台詞文字）
python tools/rehearse.py --run a --script rehearsal-local/show-v1.json --plan a              # 固定腳本，不啟動任何模型程序
python tools/rehearse.py --run b --script rehearsal-local/show-v1-b.json --plan b --sim --model-session   # 三種突發事件，真模型只在這裡
python tools/rehearse.py --run c-dry --script rehearsal-local/show-v1.json --plan c --sim --wake-cmd '["python","tools/fake_director.py"]'   # 假導播乾跑，不是 (c) 正式演練
python tools/rehearse.py --run c-dry2 --script rehearsal-local/show-v1.json --plan c --sim --standby   # 假導播值班版（watch 常駐，異常時 recover），不是正式演練
# 正式接手（由主人執行，輸出 runs/c2）：先在另一個終端機 `python control.py watch`，出現 waiting_director 後再執行 `python control.py recover --by director`
python tools/check_audio.py rehearsal-local/runs/a                                           # 聲音驗證數字 → audio-check.json
```

錄影存到 `rehearsal-local/runs/<run>/`：`<run>-rec.webm`（瀏覽器原始錄影，保留）與 `<run>.mp4`（ffmpeg 轉成 1280×720、50 fps，聲音取自錄影本身）。錄影用頁面內 `getDisplayMedia`（只選本分頁：`--auto-accept-this-tab-capture`；`suppressLocalAudioPlayback` 讓聲音不從主人電腦的喇叭出來；不擷取桌面、其他視窗、麥克風或系統聲音）加 `MediaRecorder`，資料每秒交給 Python 寫檔。擷取到的若不是本分頁（`displaySurface` 不是 `browser`）就取消。錄影長度與實際錄影時間相差超過 1 秒、或缺畫面或聲音，就不產出 mp4，並在 `result.json` 寫明原因。影片從按下「開始演出」前 0.3 秒起算（`trim_start_s`）。一次只跑一場。錄影用有頭模式（視窗放在螢幕外），需要桌面工作階段。

伺服器行程層級的計數（`/api/counters`）：`ext_connect` 對外 socket 連線、`ext_dns` DNS 查詢、`child_procs` 啟動的子行程（只計數，不記位址與參數）。(a) 三者都必須是 0。(b) 的常駐模型程序由伺服器啟動，會計入 `child_procs`（1 個）；它自己的網路連線發生在子行程裡，不在伺服器行程的稽核範圍內，所以 `ext_connect` 仍應為 0，這點要照實寫，不能當成「模型程序沒有連外」的證據。

## 限制

- 只有一個角色（貓耳主持人），沒有換角色流程。
- 目前沒有接真實直播留言來源，觀眾提問只能用模擬注入。
- 遊戲卡住的偵測看的是「畫面有沒有前進」（`web/gameprogress.js`）：一格只有在遊戲的更新跑完、同一格的 `world.render` 也跑完、而且 WebGL context 沒有遺失時才算前進；伺服器只用這個「alive」訊號（與開賽的 `start`）延長沉默時間，遊戲的其他事件（吃到、撞牆等）不算，因為畫面凍住時更新還會送出它們；遊戲更新丟例外、畫面的 render 丟例外、context 遺失或凍住時都不前進，5 秒後視為卡住。倒數、暫停、結算、暖機與重開時更新和畫面都照跑，不會誤判。背景：播出頁切到背景時，瀏覽器停掉畫面更新，伺服器不把它當成卡住：背景期間不算沉默時間、不重開、場景不動，只通知導播一次（記為 `page_hidden`）；值班的 `control.py watch` 也會印出一行背景通知（`result: page_background`，不結束、不需要接手）。回到前景後沉默時間從零重算（`page_visible`），等開賽的計時也從回前景重算；沒有人接手就照常走。頁面狀態以每秒的心跳為準：重新整理、漏掉事件都會自己恢復，舊頁面關閉時不回報背景。背景超過導播逾時（`wake_timeout_s`，預設 120 秒）就交給導播：進入等導播，導播沒接手再依 `giveup_cue` 收尾（與其他等導播的情況相同）。
- 緊急停止後要照「緊急停止與安全畫面」的三步重新開始（重啟伺服器、重新整理播出頁、再按開始）；只做其中一步不會恢復。
- 語音中斷：音訊在播到一半被系統中斷時，每句最長等「語音長度加 1 秒」就結束，並嘗試 `resume()`；救不回來就只出字幕，之後不補播舊句。只有假的音訊環境測試，真實裝置上的中斷沒有實測。
- 重開還沒完成就交還：開賽會等重開完成（新遊戲載入、閘門放行）才開始；若重開一直沒完成，比賽不會開始，要導播重新下指令。交還或重開後，沉默計時要等遊戲送來 `start` 才開始（5 秒）；等開賽最多 20 秒（`START_WAIT_S`，大於播出頁重開最長 11 秒加開賽延後），超過才算卡住並計入重開次數。重開逾時（`reload_timeout_s`）伺服器只記錄，不會通知播出頁。等待中的開賽會在新的 `reload_game`、緊急停止、切到備援或安全畫面、導播接手、重開失敗時作廢。
- 重開換頁時的小聲響（約 0.04 秒、約 −50 dB）：來源是播出頁切鏡頭（`player.js` 的 `setupGame` 呼叫 `onCameraToggle`，`snake.html` 的 `Lh` 會 `Ze.unlock()` 並播 `playUI`，屬於遊戲的介面提示音）。備援畫面時遊戲增益已經是 0（`guardGameAudio` 在新的 AudioContext 連接時就把增益設為 0，`syncAudio` 之後也維持 0），所以這聲響在備援時不出聲。本機錄音量測（導播接手、備援、沒有人說話，送 `reload_game`）：換頁前後 12 秒與換頁前後 3 秒的最大值都是 −91 dB，沒有測到聲響。量測只涵蓋導播送出的重開，卡住觸發的重開走同一條 `reload_game` 與同一個備援靜音，但沒有分開量。
- 預設主持人（`widgets/ai-host` 的 host.psd）的眨眼與眉毛動作會因圖層名稱改動而改變，合併前要看一次畫面。
- 播出頁需要有硬體加速的瀏覽器，否則幀率太低，錄影會斷。
- 語音：曉伊是 edge-tts（非官方介面）；能否用於公開或營利直播尚未確認，開播前要由主人決定。只用於本機彩排。
- 語音只在開演前產檔。演出中若缺檔就靜音加字幕，不會臨時補產。
- 待機台詞（`sudden.game_stall.idle`，選填）：只在本機腳本裡，公開範例與測試一律用合成句；等導播時於 F1、F2 之後輪播，接手、交還、stop 立刻切掉。沒有這個欄位就維持原本的備援畫面。
- 字幕排隊：播出頁在上一句語音播放中收到新字幕時會等它播完才顯示，避免切掉語音（反應句如道具失敗、重開完成）。排隊的句子字幕與語音同時出現，但會比伺服器的計時晚，最長以上一句的長度為準。 音訊中斷或沒有語音檔時，字幕立刻出現，但每句照原本長度顯示完才換下一句，不會一閃而過（`web/player.js` 的 `showSub`，`web/subaudio.js` 的 `onEnd(true)`）。開始演出時音訊恢復最多等 3 秒（`RESUME_MAX_S`），之後只出字幕、節目照開。
- 音字同步：播出頁開演前用 Web Audio 把所有語音檔解碼到記憶體（`/api/voices`），開始演出時排程播放，不再臨時載入。舊版 (b) 有一句晚 0.47 秒，原因是遊戲開始時的載入與語音同時發生，已改為重開比賽延後 0.7 秒開始。
  - **更正**：先前寫的「0.008／0.009／0.01 秒」是播放紀錄與字幕時間的差，不是影片裡的音字差，不能當作成片同步的證據。
  - 成片量測（`tools/av_sync.py`，只讀 mp4；字幕第一格對上該句語音在影片中的聲音起點）：
    - a3（劇本 a，單一標記對齊）：36 句全部在 0.12 秒內，平均 −0.017 秒，最大絕對誤差 0.093 秒。通過。
    - b3（劇本 b，單一標記）：49 句中 47 句在 0.12 秒內，最大 0.14 秒（85.9 秒 −0.137、98.6 秒 −0.140）。**未通過**，當時未記錄 CPU。
    - b4（劇本 b，單一標記，有 CPU 與 paint 紀錄）：49 句中 48 句在 0.12 秒內，最大 0.135 秒（240.0 秒，結尾）。**未通過**。CPU 平均 80.9%、最高 100%。同一段的線性擬合殘差最大只有 0.042 秒，表示主要是時鐘漂移。
    - b5（劇本 b，**開頭與結尾兩個標記、線性對應**）：48 句全部在 0.12 秒內，平均 +0.045 秒，最大 0.092 秒。**通過**。CPU 平均 82.3%、最高 96.9%。
    - **連線監看（修正後的 tree_monitor，conn-check-1，一場完整節目、--no-capture）**：伺服器行程（server.py）的外部 TCP 端點 0 個（伺服器行程有出現過，取樣 385 次、198 秒）；整棵樹的外部 TCP 端點 4 個，全部是 chrome.exe（瀏覽器自己的服務連線，IP：108.177.x、Google 網域的 2404:/2001: 位址與 5228 埠），頁面本身沒有外部請求（browser_requests_nonlocal = 0）。UDP：有遠端位址的 0 個；另有 1017 次看到沒有遠端位址的 UDP 套接字，無法判斷對象，所以不能說沒有 UDP 外連。node.exe 是 Playwright 的驅動程式。限制：TCP 每 0.5 秒取樣一次。舊的「伺服器外部連線 0」證據來自修正前的監看（早退後清空紀錄），不採用。
    - **重新量（v2，修正後的 av_sync；舊 sync.json 保留）**：a3 36/36 通過，最大 0.093 秒；b5 48/48 通過，最大 0.092 秒；c-dry3 48 句中 7 句超出 0.12 秒（最大 0.321 秒），未通過，另 1 句被切掉不在應量之列；c2-synced 38 句配對、1 句片頭字幕未配對（clipped_at_video_start），依規則未通過。
    - c-dry3（假導播，備援畫面停 65 秒才接手，單一標記）：48 句中 41 句在 0.12 秒內，最大 0.321 秒。**未通過**。超出的都是字幕比聲音晚（+0.16 到 +0.32 秒），字幕送出到畫出只差約 0.01–0.03 秒，線性殘差也偏大，原因未查明。
    - c2-synced（c2 畫面不動，聲音依量到的偏移 −0.435 秒重混）：38 句量到，平均 0.0 秒，最大絕對誤差 0.095 秒，全部在 0.12 秒內。1 句在片頭就已顯示字幕，無法量到。**此為事後重混（依量到的偏移改聲音，畫面不動），不是現場錄影，不作為驗收依據；產生它的 `tools/remix_synced.py` 已移除（它呼叫的 `mix_voice` 已不存在）。**
- 領先易主：遊戲本身不送出「換人領先」事件，播出頁是比較兩邊分數推導的。分差要到 2 分以上才算領先，換人後 8 秒內不重複觸發（冷卻）；分數不穩時靠分差門檻避免來回觸發。這假設分數是整數、同一局內分數不會倒退，若遊戲實際規則不同，要重新檢查。「領先易主」台詞是依完整台本補上缺的句子（經主人同意），既有台詞沒有改動；新句子的語音在開演前用曉伊產檔。
- 觀眾提問會讓節目時間停下來，比賽不會停：沒有人接手的演出若在比賽中連續處理兩次以上提問，倒數台詞可能晚到比賽結束後才講。
- 在開賽點和下一個安全 cue 之間（正式節目約 7 秒）接手，又不指定位置就交還，會從開賽點之前的安全 cue 接回，等於重打一場；要接著同一場就用 `--to` 指定比賽中的 cue。
- 重開比賽：重新載入遊戲只確認可用，仍停在備援畫面，只有 B4 的「開始比賽」會真的開賽（避免開兩次）。重開還沒完成就交還時，開賽會等重開完成（見上）。
- 冷啟動模型：常駐的 claude 程序在第一次提問時超過 3 秒（實測 3.01 秒逾時，見 `rehearsal-local/probe-model.json`），因此第一則提問會落到備援句；之後的提問約 1 秒內回答。3 秒上限沒有放寬。
