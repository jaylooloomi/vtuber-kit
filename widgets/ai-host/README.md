# AI 主持人

貓耳主持人一邊看貪食蛇對戰一邊講解、閒聊、回觀眾留言。全部在自己的電腦上跑。

## 開始

需要 Python 3.10 以上，以及已登入的 [Claude Code](https://claude.com/claude-code)（`claude` 指令）。

```bash
cd widgets/ai-host
pip install -r requirements.txt
python server.py
```

打開 <http://127.0.0.1:8766/live.html>，按「開始直播測試」。下方輸入框可以假裝觀眾留言。放進 OBS 用 `live.html?obs=1`，會藏起按鈕和輸入框（尚未在 OBS 實測，開始鈕仍要先按一次）。

主持人畫出來、遊戲也載好之後，開始鈕才能按，電腦忙的時候要等 10～20 秒。開始前會一直確認兩邊都還在，按下的那一刻也再看一次；中途壞掉就先關上開始鈕。沒人在旁邊時可以加 `autostart=1`（例如 `live.html?obs=1&autostart=1`，預設關閉），一樣等兩邊都好了才自己開始；它只等於按下開始鈕，不會接 YouTube，也不會開播。一般瀏覽器會擋住沒人按過的聲音，這時按鈕會留著等人按。

角色檔不見、壞掉、少了臉或眼睛嘴巴的圖層，或 45 秒沒載完，會提示並換回橘髮（連外表描述一起換）；橘髮也載不到就顯示錯誤，不能開始。遊戲載不到會自動重載一次，再不行就顯示錯誤，不能開始。45 秒只算頁面在前景的時間。畫面上只寫簡單的說明，詳細原因在瀏覽器的主控台（F12）。

## 沒人在旁邊時

```bash
python watch.py                              # 自己開伺服器和主持人視窗，之後一直看著
python watch.py <YouTube 直播網址>            # 同上，並接上留言
python watch.py --query "obs=1&autostart=1&host=02"   # 換角色
python watch.py --no-page                    # 頁面由 OBS 開：只看著伺服器，頁面沒了只寫紀錄，不重開
```

**收工要在這個視窗按 Ctrl+C**，頁面和伺服器會一起關。只關掉主持人視窗會被當成意外，會再打開。主持人視窗要有 Edge 或 Chrome，用的是另外的暫存設定，不影響平常的瀏覽器；不要縮到最小，縮小時瀏覽器不會畫。

| 發生什麼 | 怎麼處理 |
| --- | --- |
| 開始後人物壞掉、空白、畫面停住 12 秒 | 先停說話，換成橘髮，好了接著演 |
| 開始後遊戲壞掉、空白、畫面停住 12 秒 | 先停說話，重載遊戲，開新的一局 |
| 人物或遊戲各救過 3 次又壞 | 蓋上「主持人先休息一下」的安全畫面，不再重試 |
| 頁面關掉、當掉，或 90 秒沒動靜 | 看守程式重開頁面，最多 5 次（`--restarts`） |
| 伺服器不見，或 45 秒不回應 | 看守程式重開伺服器，最多 5 次；頁面不動，重開期間的 YouTube 留言會補回，不會重複回 |
| 重開次數用完 | 看守程式停下，原因寫在紀錄最後一行。伺服器救不回來時頁面會留著 |
| 30 分鐘沒有節目在演 | 伺服器自己關，看守程式不會再開 |

分頁在背景、電腦很慢或睡著的時間都不算停住。用 `POST /comment` 送來、頁面還沒拿走的留言（不到一秒）在伺服器當掉時會不見，因為留言不寫進檔案。

自動關閉是為了省 YouTube 額度：接上以後，不管有沒有人在看，伺服器都會一直讀留言。`IDLE_MINUTES` 改等待分鐘數（0 是不關；背景分頁一分鐘才動一次，不要設到 5 以下），`IDLE_KEEP=page` 改成只要直播頁開著、還沒開始也不關。

紀錄在 `logs/`（不進版控）：`server.log` 是節目開始、換人、重載、斷線、語音和 AI 失敗、開關，`watch.log` 是看守和重開。每行有時間和原因，不寫留言、觀眾名字和網址；每種最多約 2 MB，舊的會被換掉。

同一個埠只能開一個伺服器，第二個會說明原因後結束。要同時開兩個，用環境變數 `PORT` 換一個埠。

## 怎麼運作

| 情況 | 誰講話 |
| --- | --- |
| 撞牆、砍尾巴、最後十秒 | `web/commentary.js` 內建台詞，要馬上反應 |
| 回留言、閒聊、賽後聊天 | AI 現想，約 1～2 秒 |
| AI 斷線或太慢 | 自動改用內建台詞，節目不停 |

AI 暫時不能用時（還沒暖好、忙碌、逾時、斷線），觀眾留言會保留，每幾秒再試一次，超過 3 分鐘才放棄；只有 AI 給的台詞不合格，連續 3 次才丟掉那則；AI 依 `persona.md` 回空台詞代表略過，不會重試。回留言最多等 30 秒、閒聊 12 秒；開新的 claude 程序最多等 60 秒，電腦忙的時候剛開台可能要等一下才會回。

- **改個性和詞彙**：編輯 `persona.md`，重開伺服器。
- **換角色**：網址加 `?host=編號`，例如 `live.html?obs=1&host=02`，見[角色](#角色)。個性和聲音目前共用；外表描述跟著實際出場的角色走，寫在 `web/characters/list.json` 的 `look`（橘髮的在 `web/hosts.js`）。沒寫 `look` 的角色，AI 被問到外表會帶過，不會亂講。
- **換模型**：設定環境變數 `HOST_MODEL`，預設 `claude-haiku-5-5`。
- **接直播平台**：把留言用 `POST /comment` 送進來，內容 `{"name":"名字","text":"留言"}`，加上標頭 `X-Live: 1`。Twitch 還沒接。

## 角色

| 編號 | 名稱 | 直播頁 | 舊名稱（仍可用） |
| --- | --- | --- | --- |
| 無 | 橘髮（預設） | `live.html` | |
| 01 | 音澪：青綠雙馬尾、貓耳耳機 | `live.html?host=01` | |
| 02 | 緋碼：粉髮貓耳連帽 | `live.html?host=02` | `pinkhood` |
| 03 | 琥星：金色短髮、護目鏡、耳麥 | `live.html?host=03` | |
| 10 | 夜喵：黑髮紫光貓耳 | `live.html?host=10` | `neko` |

沒列在清單裡的名稱一律用橘髮。只看角色、不開直播：`character.html?host=02`。

每位在 `web/characters/編號/` 有四個檔，清單是 `web/characters/list.json`：

| 檔案 | 用途 |
| --- | --- |
| `character.psd` | 會動的角色檔，直播頁用這份 |
| `original.png` | 1024×1024 原始大圖 |
| `idle.webm`、`talk.webm` | 待機和說話的循環影片，各 7.2 秒、透明背景、沒有聲音，給不能跑網頁的地方用（尚未在 OBS 實測） |

清單裡的角色在直播頁和預覽頁都關掉胸口擺動，只跟著身體呼吸，和影片一致；新角色自動套用，不用另外設定（`web/rig/still-chest.json`）。橘髮照舊。

要加新角色，看 [tools/character 的「放進專案」](../../tools/character/README.md#5-放進專案)。

## 接 YouTube 留言

1. 環境變數 `YOUTUBE_API_KEY` 放 YouTube Data API v3 的金鑰，不要寫進檔案。
2. 在 YouTube 建立直播，瀏覽權限選**不公開**；選「私人」會讀不到。還沒開播的預定直播也能測聊天室。
3. 按直播頁的「YouTube」貼上網址，或啟動時直接帶：`python server.py <直播網址>`（`watch.py` 也一樣）。

只讀留言，不會在 YouTube 上發言。接上之前的舊留言不回；斷線會自動重連。官方免費額度每天 10,000 點、讀一次 5 點，所以熱鬧時約 4 秒讀一次、安靜時約 10 秒，額度不夠時放慢到約 18 秒，讓 8 小時直播用得完。可用 `YOUTUBE_UNITS`、`YOUTUBE_HOURS` 調整。伺服器重開後會接著算，不會多用一份。

## 安全

- AI 沒有任何工具權限，留言只會變成文字，碰不到電腦裡的檔案。
- 伺服器只聽本機；洗版、連結、部分髒話會先擋掉。過濾不可能完美，公開直播要有人看著。
- 留言和戰況會送到 Claude，台詞文字會送到微軟語音服務。留言不寫進檔案；語音快取在 `tts-cache/`，不進版控。
- 她被問到會承認自己是 AI。

## 說話風格的依據

看了幾段台灣 VTuber 的公開雜談，歸納習慣後自己寫台詞，沒有照抄任何人的招牌句：先重複觀眾的話再接、愛說反話、自嘲、講一半改口、句子長短差很多。另外參考：

- [Neuro-sama 觀眾研究](https://arxiv.org/html/2509.10427v1)、[觀眾如何看待 AI VTuber](https://arxiv.org/html/2509.20817v1)：個性一致比像真人重要
- [PTT VTuber 用語整理](https://www.ptt.cc/bbs/Vtuber/M.1636690628.A.3FC.html)

## 素材來源

| 內容 | 來源 | 授權 |
| --- | --- | --- |
| `web/rig/`（角色動畫程式） | [Anime2.5DRig](https://github.com/852wa/Anime2.5DRig) `d9c80ac`，未附鏡頭追蹤模型與範例角色；`lib/app.js` 改了一行，可以讀 `web/characters/` 的角色 | MIT，見 `web/rig/LICENSE` |
| `web/rig/host.psd`、`host-original.png` | AI 生成的原創角色，以 [See-through](https://github.com/shitagaki-lab/see-through) 拆圖層後手動修整 | 本專案自有 |
| `web/characters/`（01、02、03、10） | 立繪來自本專案 `feature/live2d-80` 分支的 `studio/art`（`1.png`、`2.png`、`3.png`、`10.png`），經 Codex 圖片生成重畫成大圖，以 See-through 拆圖層後用 `tools/character` 修整；影片由角色檔逐格擷取 | 本專案自有 |
| `web/snake.html` | [vtuber-playbox](https://github.com/jaylooloomi/vtuber-playbox) 的 3D 貪食蛇，加了音量控制 | 本專案自有 |
| 語音 | [edge-tts](https://github.com/rany2/edge-tts)，非官方的微軟語音介面 | 正式營利直播前建議換成 Azure 官方語音 |

## 測試

```bash
python tests/test_host.py
python tests/test_unattended.py   # 紀錄、重開後補讀留言、自動關閉、同一個埠、看守程式
```

有裝 Node.js 時，會一起跑留言（`live-page.test.js`）、角色切換和清單（`characters.test.js`）、等主持人就緒和開始後的看守（`host-ready.test.js`）的測試。

`python tests/test_browser.py` 用真的 Edge 開直播頁檢查（約兩三分鐘，語音和 AI 都是假的，不連外面），要另外有 `playwright-core` 或 Python 的 `playwright`。
