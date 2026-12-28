# 做一個會動的主持人角色

一張角色圖 → 拆圖層 → 修圖層 → 會眨眼、轉頭、對嘴的角色。`neko`（黑髮紫光貓耳）就是照這份做出來的，2026-12-28 實測；`pinkhood`（粉髮貓耳連帽）戴著帽子，多了一支專用程式，見[戴帽子的角色](#戴帽子的角色pinkhood)。

## 準備

- 角色圖要是自己的，或確認可以公開使用，並記下來源。這個 repo 是公開的。
- `pip install gradio_client pillow psd-tools numpy`（`pinkhood.py` 另外要 `opencv-python-headless`）、Node.js、`playwright-core` 和 Edge（檢查用）。
- 開一個工作資料夾（下面叫 `work/`），中間檔都放那裡，不要簽入。

## 步驟

### 1. 準備兩張圖

用圖片生成工具（當時用 Codex 內建的）以角色圖為參考，做出兩張 1024×1024、純白背景的 PNG：

- `work/host.png`：正面、頭擺正、雙眼張開、**嘴巴閉合**、半身到腰部，頭頂和兩側留約 6% 空白，頭髮不裁切。
- `work/open.png`：以 `host.png` 為底，只把嘴巴改成小張嘴，其他不變。

原圖太小（例如 308×373）不能直接拆，會糊。用 `codex exec` 時**指令要寫成一行**：當時換行後面的內容沒有送到，存檔位置和修改要求都不見了。

### 2. 拆圖層（約 3 分鐘）

```bash
python tools/character/split.py work/host.png work/host.psd
python tools/character/sheet.py work/host.psd work/sheet.png
```

用的是 [See-through 免費線上版](https://huggingface.co/spaces/24yearsold/see-through-demo)，不用登入，但**圖會上傳到 Hugging Face**。打開 `sheet.png` 看有沒有拆錯。

免費額度用完時，可以登入 Hugging Face 免費帳號再跑：註冊不用手機，每天有 5 分鐘額度。

### 3. 修圖層

複製 `neko.json` 改成新角色的設定，座標都是在 1024×1024 圖上量的像素：

| 欄位 | 用途 |
| --- | --- |
| `mouth_close` | 閉嘴線條的範圍 `[左, 上, 右, 下]`，去掉多帶的膚色 |
| `mouth_open`、`mouth_open_inner` | 張嘴圖要切的範圍（留一圈膚色），和嘴巴在裡面的位置 |
| `clip` | 要移到瀏海上面的髮飾；沒有就刪掉這欄 |
| `bow_y` | 這個高度以下的頭飾和後髮重複，刪掉；沒有就刪掉這欄 |
| `back_hair` | 後髮中空要補滿的上下範圍和顏色 |
| `eyelids` | 閉眼線的位置、寬度、弧度和顏色；`mirror` 是左右眼對稱點的 x 相加 |

```bash
python tools/character/fix.py tools/character/neko.json work
node tools/character/pack.cjs tools/character/neko.json work widgets/ai-host/web/rig/neko.psd
```

`pack.cjs` 會順便把眼睛圖層的 `-l`、`-r` 改成 `-1`、`-2`。不改的話眼睛完全不會動，也不會報錯。

自己加圖層前要知道：

- 前後順序看 PSD 裡的排列；跟頭動還是跟身體動看名稱。`headwear`、`front hair`、`back hair` 和五官跟頭動，`topwear`、`handwear`、`neck` 跟身體動。
- 同一個名稱加 `-1`、`-2` 可以放在不同的前後位置，動法一樣。
- 直播頁只會顯示 `eye_close` 這一種閉眼圖層，眨眼和開心共用，所以**弧度要小**，太彎會變成每次眨眼都在笑。`pinkhood` 用 9 像素。

#### 戴帽子的角色（pinkhood）

帽子有一部分在頭髮後面、一部分在頭髮前面，只有一層 `headwear` 時一定有一邊是錯的，`fix.py` 也只處理一層。`pinkhood.py` 把帽子拆成內側（`headwear-1`，最後面）、下半（`headwear-2`，頭髮後面）和上半（`headwear-4`，最前面），髮夾（`headwear-3`）和辮子（`back hair-2`）也獨立出來。

這支是**她專用的**，座標都寫在程式裡，不能直接套到別的角色；做法可以參考。工作資料夾要有 `host.psd`、`host.png`、`open.png`：

```bash
python tools/character/fix.py tools/character/pinkhood.json work
python tools/character/pinkhood.py work
node tools/character/pack.cjs tools/character/pinkhood.json work widgets/ai-host/web/rig/pinkhood.psd
```

順序不能對調，`pinkhood.py` 會蓋掉 `fix.py` 的閉嘴線。設定檔的 `layers` 是它輸出的圖層順序檔；有這欄時，`pack.cjs` 只放順序檔列出的圖層，並裁掉空白、清掉透明處看不見的顏色。畫面不變，14.8 MB 變 3.1 MB。

做的時候學到的：

- 拆圖後邊緣會帶灰色。看得到的地方可以換回 `host.png` 的像素，但眼睛和眉毛底下不能換，否則閉眼時會留下輪廓。
- 換像素時，會動的上層附近要留空，不然下面那層會印到上層的邊線。
- 外套要往帽緣底下延伸，帽子內側要整片補滿，轉頭才不會露出背景。
- 先把圖層疊回去跟 `host.png` 比，差不多了再開瀏覽器。
- 大範圍模糊在縮小的圖上算、只算有內容的範圍，會快很多。

### 4. 檢查

```bash
cd widgets/ai-host/web && python -m http.server 8765 --bind 127.0.0.1
# 另開一個視窗，在 repo 根目錄
node tools/character/check.cjs neko.psd work
```

8765 埠有別的程式在用時，兩邊都換成別的，例如 `python -m http.server 8791 --bind 127.0.0.1` 和 `node tools/character/check.cjs neko.psd work 8791`。找破洞時把背景換成綠色比較容易看到。

逐張看截圖。這些是真的遇過的問題：

| 看到什麼 | 原因和修法 |
| --- | --- |
| 眼睛不動 | 圖層名結尾要是數字 |
| 髮飾不見了 | 被瀏海蓋住，用 `clip` 拆出來 |
| 轉頭時臉旁邊透出背景 | 後髮中空，用 `back_hair` 補 |
| 轉頭時蝴蝶結疊影 | 同一個飾品在兩層都有，用 `bow_y` 刪一份 |
| 閉眼時眼皮有色斑 | 通用閉眼圖造成的，用 `eyelids` 畫專屬的 |
| 每次眨眼都像在笑 | 閉眼線太彎，把 `eyelids` 的 `arch` 改小 |
| 帽子蓋住頭髮，或被頭髮蓋住 | 帽子要拆成內側、下半、上半，見[戴帽子的角色](#戴帽子的角色pinkhood) |

要逐格錄影時，除了 `performance.now`，rig 內部的 `simulationTime` 也要固定，否則分段錄的接縫會跳一下；瀏覽器加 `--use-angle=d3d11` 用顯示卡畫會快很多。

用眼睛看動起來的樣子：<http://127.0.0.1:8765/character.html?model=neko.psd>

### 5. 接進直播頁

`live.html?host=neko`、`live.html?host=pinkhood`。再加新角色時，把名字加進 `live.html` 判斷 `host` 的那一行。角色比較寬、側欄放不下時，像 `#host.pinkhood` 那樣加一條只給它用的樣式，不要改共用的 `#host`。一般和 `obs=1` 都要看：頭頂和兩側有沒有被切掉、長字幕有沒有蓋到嘴。角色圖來源記到 [ai-host 的素材來源](../../widgets/ai-host/README.md#素材來源)。

## 還沒試過

OBS 裡的畫面、長時間連續播。個性和聲音目前跟橘髮主持人共用。
