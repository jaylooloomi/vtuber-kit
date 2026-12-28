# 做一個會動的主持人角色

一張角色圖 → 拆圖層 → 修圖層 → 會眨眼、轉頭、對嘴的角色。`neko`（黑髮紫光貓耳）就是照這份做出來的，2026-12-28 實測。

## 準備

- 角色圖要是自己的，或確認可以公開使用，並記下來源。這個 repo 是公開的。
- `pip install gradio_client pillow psd-tools numpy`、Node.js、`playwright-core` 和 Edge（檢查用）。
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

### 4. 檢查

```bash
cd widgets/ai-host/web && python -m http.server 8765 --bind 127.0.0.1
# 另開一個視窗，在 repo 根目錄
node tools/character/check.cjs neko.psd work
```

逐張看截圖。這些是真的遇過的問題：

| 看到什麼 | 原因和修法 |
| --- | --- |
| 眼睛不動 | 圖層名結尾要是數字 |
| 髮飾不見了 | 被瀏海蓋住，用 `clip` 拆出來 |
| 轉頭時臉旁邊透出背景 | 後髮中空，用 `back_hair` 補 |
| 轉頭時蝴蝶結疊影 | 同一個飾品在兩層都有，用 `bow_y` 刪一份 |
| 閉眼時眼皮有色斑 | 通用閉眼圖造成的，用 `eyelids` 畫專屬的 |

用眼睛看動起來的樣子：<http://127.0.0.1:8765/character.html?model=neko.psd>

### 5. 接進直播頁

`live.html?host=neko`。再加新角色時，把名字加進 `live.html` 判斷 `host` 的那一行。角色圖來源記到 [ai-host 的素材來源](../../widgets/ai-host/README.md#素材來源)。

## 還沒試過

OBS 裡的畫面、長時間連續播。個性和聲音目前跟橘髮主持人共用。
