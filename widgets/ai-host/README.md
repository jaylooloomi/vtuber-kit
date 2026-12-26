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

- **改個性和詞彙**：編輯 `persona.md`，重開伺服器。
- **換模型**：設定環境變數 `HOST_MODEL`，預設 `claude-haiku-5-5`。
- **接直播平台**：把留言用 `POST /comment` 送進來，內容 `{"name":"名字","text":"留言"}`，加上標頭 `X-Live: 1`。YouTube、Twitch 還沒接。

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
| `web/snake.html` | [vtuber-playbox](https://github.com/jaylooloomi/vtuber-playbox) 的 3D 貪食蛇，加了音量控制 | 本專案自有 |
| 語音 | [edge-tts](https://github.com/rany2/edge-tts)，非官方的微軟語音介面 | 正式營利直播前建議換成 Azure 官方語音 |

## 測試

```bash
python tests/test_host.py
```
