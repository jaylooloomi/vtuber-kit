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

## 怎麼運作

| 情況 | 誰講話 |
| --- | --- |
| 撞牆、砍尾巴、最後十秒 | `web/commentary.js` 內建台詞，要馬上反應 |
| 回留言、閒聊、賽後聊天 | AI 現想，約 1～2 秒 |
| AI 斷線或太慢 | 自動改用內建台詞，節目不停 |

AI 暫時不能用時（還沒暖好、忙碌、逾時、斷線），觀眾留言會保留，每幾秒再試一次，超過 3 分鐘才放棄；只有 AI 給的台詞不合格，連續 3 次才丟掉那則；AI 依 `persona.md` 回空台詞代表略過，不會重試。回留言最多等 30 秒、閒聊 12 秒；開新的 claude 程序最多等 60 秒，電腦忙的時候剛開台可能要等一下才會回。

- **改個性和詞彙**：編輯 `persona.md`，重開伺服器。
- **換角色**：網址加 `?host=neko` 換成黑髮紫光貓耳主持人，`?host=pinkhood` 換成粉髮貓耳連帽主持人，例如 `live.html?obs=1&host=neko`；不加就是原本的橘髮主持人。個性和聲音目前共用，`persona.md` 裡的外觀描述仍是橘髮。想做新角色看 [tools/character](../../tools/character/README.md)。
- **換模型**：設定環境變數 `HOST_MODEL`，預設 `claude-haiku-5-5`。
- **接直播平台**：把留言用 `POST /comment` 送進來，內容 `{"name":"名字","text":"留言"}`，加上標頭 `X-Live: 1`。Twitch 還沒接。

## 接 YouTube 留言

1. 環境變數 `YOUTUBE_API_KEY` 放 YouTube Data API v3 的金鑰，不要寫進檔案。
2. 在 YouTube 建立直播，瀏覽權限選**不公開**；選「私人」會讀不到。還沒開播的預定直播也能測聊天室。
3. 按直播頁的「YouTube」貼上網址，或啟動時直接帶：`python server.py <直播網址>`。

只讀留言，不會在 YouTube 上發言。接上之前的舊留言不回；斷線會自動重連。官方免費額度每天 10,000 點、讀一次 5 點，所以熱鬧時約 4 秒讀一次、安靜時約 10 秒，額度不夠時放慢到約 18 秒，讓 8 小時直播用得完。可用 `YOUTUBE_UNITS`、`YOUTUBE_HOURS` 調整。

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
| `web/rig/`（角色動畫程式） | [Anime2.5DRig](https://github.com/852wa/Anime2.5DRig) `d9c80ac`，未附鏡頭追蹤模型與範例角色 | MIT，見 `web/rig/LICENSE` |
| `web/rig/host.psd`、`host-original.png` | AI 生成的原創角色，以 [See-through](https://github.com/shitagaki-lab/see-through) 拆圖層後手動修整 | 本專案自有 |
| `web/rig/neko.psd`、`neko-original.png` | 本專案擁有者用 AI 生成的角色，經 Codex 圖片生成重畫成高解析版，以 See-through 拆圖層後用 `tools/character` 修整 | 本專案自有 |
| `web/rig/pinkhood.psd`、`pinkhood-original.png` | 參考圖由本專案擁有者提供並確認可公開；大圖與張嘴版用 Codex 圖片生成重畫，以 See-through 拆圖層後用 `tools/character` 的自寫程式修整 | 本專案自有 |
| `web/snake.html` | [vtuber-playbox](https://github.com/jaylooloomi/vtuber-playbox) 的 3D 貪食蛇，加了音量控制 | 本專案自有 |
| 語音 | [edge-tts](https://github.com/rany2/edge-tts)，非官方的微軟語音介面 | 正式營利直播前建議換成 Azure 官方語音 |

## 測試

```bash
python tests/test_host.py
```
