# 2am VTuber Kit — 直播配件與互動元件庫

專為 **VTuber 2am** 整理的直播配件、OBS 畫面框、待機場景、網頁互動小元件與 VTube Studio 道具包。

- 🎙️ **[直播角色工作室](studio/)**　80 位三視角角色、分層素材下載、50 種動作、面捕、語音嘴型與 OBS 透明來源。
- 🎮 **配套直播小遊戲大廳（VTuber Playbox）**：https://jaylooloomi.github.io/vtuber-playbox/
- 📦 **遊戲專案 Repo**：https://github.com/jaylooloomi/vtuber-playbox

## 目錄規劃

```text
vtuber-kit/
├── overlays/   # OBS 直播畫面框、遊戲外框、聊天室樣式
├── scenes/     # 開台待機（Starting Soon）、休息中（BRB）、下播畫面（Ending）
├── widgets/    # OBS Browser Source 互動網頁小元件（倒數器、狀態條、趣味彈幕等）
├── props/      # VTube Studio 配件、頭飾、桌上小物、互動掛件與貼圖
└── alerts/     # 訂閱、追隨、抖內通知動畫與音效素材
```

## 已完成的元件

- [`widgets/ai-host/`](widgets/ai-host/)：AI 主持人。即時講解貪食蛇、自己想台詞、回觀眾留言。

## OBS Browser Source 快速接入

1. 在 OBS 來源列表新增 **「瀏覽器（Browser）」**。
2. 勾選「本機檔案」指向 `widgets/` 或 `scenes/` 內的 `.html`，或填寫 GitHub Pages 網址。
3. 建議畫布解析度設為 `1920 × 1080`，並視需求勾選「未顯示時關閉來源」。

## 規範備忘

- 所有第三方素材均須確認授權（CC0 / 商用授權）並記錄來源。
- 請勿將任何直播金鑰、個人 Email、Token 或私密連結提交至公開 Repo。
