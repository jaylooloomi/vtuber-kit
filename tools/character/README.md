# 做一個會動的主持人角色

一張角色圖 → 拆圖層 → 修圖層 → 會眨眼、轉頭、對嘴的角色。`neko`（10 夜喵，黑髮紫光貓耳）就是照這份做出來的，2026-12-28 實測；`pinkhood`（02 緋碼，粉髮貓耳連帽）戴著帽子，多了一支專用程式，見[戴帽子的角色](#戴帽子的角色pinkhood)。

## 準備

- 角色圖要是自己的，或確認可以公開使用，並記下來源。這個 repo 是公開的。
- 在 repo 根目錄執行 `pip install -r tools/character/requirements.txt`。另外要 Node.js，檢查時還要 `playwright-core` 和 Chrome。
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
| `eyelids` | 閉眼線：`x0` 外側、`x1` 內側、`y` 高度、`arch` 弧度、`width` 最粗處、顏色；`mirror` 是左右眼對稱點的 x 相加 |
| `layers` | 必填。有角色專用程式就寫它輸出的順序檔 `"order.json"`，沒有就寫 `null` |

```bash
python tools/character/fix.py tools/character/neko.json work
node tools/character/pack.cjs tools/character/neko.json work work/packed.psd
node tools/character/cleanwhite.cjs work/packed.psd work/character.psd
```

`cleanwhite.cjs` 清掉眼白裡的虹膜舊輪廓；不清的話，眼睛看旁邊時眼白上會有一條細虛線。看了沒有虛線就可以略過這步。

`pack.cjs` 遇到圖層大小不符、漏了 `layers`、順序檔有錯都會停下來說明，存檔後也會讀回來核對。它還會順便把眼睛圖層的 `-l`、`-r` 改成 `-1`、`-2`。不改的話眼睛完全不會動，也不會報錯。

自己加圖層前要知道：

- 前後順序看 PSD 裡的排列；跟頭動還是跟身體動看名稱。`headwear`、`front hair`、`back hair` 和五官跟頭動，`topwear`、`handwear`、`neck` 跟身體動。
- 同一個名稱加 `-1`、`-2` 可以放在不同的前後位置，動法一樣。
- 直播頁只會顯示 `eye_close` 這一種閉眼圖層，眨眼和開心共用，所以**弧度要小**，太彎會變成每次眨眼都在笑。`pinkhood` 用 9 像素，`neko` 用 8 像素。

#### 戴帽子的角色（pinkhood）

帽子有一部分在頭髮後面、一部分在頭髮前面，只有一層 `headwear` 時一定有一邊是錯的，`fix.py` 也只處理一層。`pinkhood.py` 把帽子拆成內側（`headwear-1`，最後面）、下半（`headwear-2`，頭髮後面）和上半（`headwear-4`，最前面），髮夾（`headwear-3`）和辮子（`back hair-2`）也獨立出來。

這支是**她專用的**，座標都寫在程式裡，不能直接套到別的角色；做法可以參考。工作資料夾要有 `host.psd`、`host.png`、`open.png`：

```bash
python tools/character/fix.py tools/character/pinkhood.json work
python tools/character/pinkhood.py work
node tools/character/pack.cjs tools/character/pinkhood.json work work/packed.psd
node tools/character/cleanwhite.cjs work/packed.psd work/character.psd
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
node tools/character/check.cjs 10 work
```

`10` 是清單裡的編號，所以新角色要先照[放進專案](#5-放進專案)放好檔案、加好清單；還沒通過的先不要簽入。

8765 埠有別的程式在用時，兩邊都換成別的，例如 `python -m http.server 8791 --bind 127.0.0.1` 和 `node tools/character/check.cjs 10 work 8791`。找破洞時把背景換成綠色比較容易看到。

逐張看截圖。這些是真的遇過的問題：

| 看到什麼 | 原因和修法 |
| --- | --- |
| 眼睛不動 | 圖層名結尾要是數字 |
| 髮飾不見了 | 被瀏海蓋住，用 `clip` 拆出來 |
| 轉頭時臉旁邊透出背景 | 後髮中空，用 `back_hair` 補 |
| 轉頭時蝴蝶結疊影 | 同一個飾品在兩層都有，用 `bow_y` 刪一份 |
| 看旁邊時眼白上有細虛線 | 虹膜舊輪廓留在眼白圖層，跑 `cleanwhite.cjs` |
| 閉眼時眼皮有色斑 | 通用閉眼圖造成的，用 `eyelids` 畫專屬的 |
| 每次眨眼都像在笑 | 閉眼線太彎，把 `eyelids` 的 `arch` 改小 |
| 帽子蓋住頭髮，或被頭髮蓋住 | 帽子要拆成內側、下半、上半，見[戴帽子的角色](#戴帽子的角色pinkhood) |

要逐格錄影時，除了 `performance.now`，rig 內部的 `simulationTime` 也要固定，否則分段錄的接縫會跳一下；瀏覽器加 `--use-angle=d3d11` 用顯示卡畫會快很多。

用眼睛看動起來的樣子：<http://127.0.0.1:8765/character.html?host=10>

### 5. 放進專案

`web/characters/` 裡的是主要版本，每個角色檔在 repo 只留一份。`studio/` 的立繪、側臉和舊拆件只當原始素材，不改也不刪。

每位一個資料夾，名稱是兩位數編號，例如 `07`。放這四個檔，合計盡量在 10 MB 以內：

| 檔案 | 內容 |
| --- | --- |
| `character.psd` | 用 `shrink.cjs` 縮小過的角色檔 |
| `original.png` | 閉嘴的 1024×1024 大圖，就是 `host.png` |
| `idle.webm`、`talk.webm` | 透明背景的待機和說話影片 |

綠底預覽、抽查圖和其他中間檔不要放。

1. 縮小角色檔。它會用 rig 自己的程式比對，貼圖和骨架有一點不同就不存檔：

   ```bash
   mkdir widgets/ai-host/web/characters/07
   node tools/character/shrink.cjs work/character.psd widgets/ai-host/web/characters/07/character.psd
   ```

2. 影片太大時再壓一次。讀的時候一定要指定 `libvpx-vp9`，不然透明會不見：

   ```bash
   ffmpeg -c:v libvpx-vp9 -i work/idle.webm -c:v libvpx-vp9 -pix_fmt yuva420p -b:v 0 -crf 26 -auto-alt-ref 0 -g 240 -row-mt 1 -cpu-used 2 -metadata:s:v:0 alpha_mode=1 idle.webm
   ```

   02 和 10 用 `-crf 26`，和壓之前逐格比，PSNR 最低 40 dB，看不出差別。07 的髮絲多，這樣還是超過 10 MB，改用 `-crf 28 -cpu-used 1`，PSNR 最低 39.5 dB。

3. 在 `widgets/ai-host/web/characters/list.json` 加一行（前一行結尾記得補逗號）：

   ```json
   {"id":"07","name":"名稱","fit":"wide","psd":"character.psd","art":"original.png","idle":"idle.webm","talk":"talk.webm","look":"銀色長髮；藍色眼睛；……"}
   ```

   `look` 是給 AI 看的外表描述，20 到 200 字，**看著 `original.png` 如實寫**髮型、眼睛、頭飾、衣服；觀眾問外表時 AI 照這個講。沒寫會測試失敗。

   `fit` 是在直播頁側欄的大小，一定要寫。新角色先用 `wide`；頭髮、耳機或翅膀在兩側被切掉，就改用再小一點的 `xwide`（10 夜喵用這個）；雙馬尾往兩側張開、`xwide` 還是會切到，再改用 `xxwide`（01 音澪、04 月輪、06 橘速、07 雪析用這個）。`alias` 是舊名稱，新角色不用寫。胸口擺動不用設定，清單裡的角色一律關掉；錄影片時也要關（`bust` 設 0），兩邊才一致。

4. 跑 `python widgets/ai-host/tests/test_host.py`。編號寫錯、檔案漏放或多放都會失敗。
5. **放進專案前一定要看構圖**。打開 `live.html?host=07`，一般和 `obs=1`、1280×720 和 1920×1080 都看：
   - 頭往兩邊轉和歪的時候，頭頂、頭髮、耳機有沒有被切掉。
   - 三到四行的字幕有沒有蓋到嘴。台詞最長 70 字，在 1280×720 會排到五行。
6. 在 [ai-host 的角色表](../../widgets/ai-host/README.md#角色)加一列，並在素材來源補上編號。

`live.html` 不用改。改了這裡的工具，先照[準備](#準備)裝好套件，再跑 `python tools/character/test_tools.py`。

## 還沒試過

OBS 裡的畫面、長時間連續播。個性和聲音目前跟橘髮主持人共用。
