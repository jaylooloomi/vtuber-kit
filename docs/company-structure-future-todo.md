# Company Structure & Future TODO — AI VTuber Studio

> Status: future planning, not implemented. The existing VTuber Kit is a toolkit of overlays, scenes, widgets, props, alerts, and a character studio. Start with a script-driven show, not a continuously running multi-agent system.

## 核心目標

打造最小可運作的 AI 直播工作室：**編劇負責節目內容、導播負責即時控制、主播負責演出**。平常讓既有 VTube 套件依固定腳本運作；只有真正需要即興判斷時才啟動模型，避免每個畫面或動作都消耗 Token。

## 最小組織架構

| 角色 | 職責 | 輸入 | 交付 |
| --- | --- | --- | --- |
| 編劇 Scriptwriter Agent | 研究近期高流量題材，挑選符合主播人設的題目；以原創方式編成劇情、梗、台詞、情境與事件 | 已授權公開來源、節目方向、歷史表現 | 節目腳本、節點時間、觸發事件、備援台詞、來源及素材授權 |
| 導播 Director Agent | 即時調度直播：OBS 場景、畫面、音效、道具、角色動作、遊戲及小元件；判斷突發事件並安全切換 | 已驗收的腳本、直播狀態、限權工具、觀眾事件 | 工具指令、實際執行結果、節目狀態、異常與回復紀錄 |
| 主播 Talent Agent / Runtime | 面向觀眾表演，維持人設、語氣和連貫劇情；平時由 VTube 角色執行固定台詞與動作，不常駐推理 | 台詞／動作腳本、經過篩選的即興事件 | 語音、嘴型、表情、動作、必要時的臨場回應 |

製作人／台主（人類）訂節目方向、角色設定、預算、直播開始/停止及緊急中止權。經紀、商務、剪輯、數據及社群營運先列為未來可擴充職能，不是首版必須常駐的 Agent。

```mermaid
flowchart TD
  P["人類製作人：方向、界限、核准"] --> W["編劇：熱門題材 → 原創腳本"]
  W --> G["腳本驗證、素材授權、演練"]
  G --> D["導播：事件路由與節目狀態"]
  D --> V["VTube / 主播：固定腳本演出"]
  D --> O["OBS / widgets / props / game"]
  E["觀眾事件、錯誤、遊戲狀態"] --> D
  D -->|確有突發狀況| A["主播 Agent 即興"]
  A --> V
  V --> R["直播狀態與結果"]
  O --> R
  R --> D
```

## 工具與權限

- 編劇：可選授權的公開搜尋工具（例如 [Agent-Reach](https://github.com/Panniantong/Agent-Reach)），保留原始連結、發文時間及可核實互動訊號；不自動發帖、不複製受保護作品、台詞、音樂或素材。
- 導播：優先使用 OBS／VTube Studio 已支援的操作介面及 VTuber Kit 元件；只開放預先允許的場景、動作、音效、道具、遊戲命令。禁止任意執行外部指令、觸碰直播金鑰或帳號設定。
- 主播：先由固定腳本播放；即興只接收適當的事件摘要，不能把聊天室留言當操作指令。模型不可直接操控 OBS、系統、付款或私訊。
- 異常：固定安全待機畫面、備援台詞、限時與重試上限、導播可回到上一安全節點、人工緊急停止；不因直播服務失效而無限喚醒模型。記錄成功與失敗，不宣稱未驗證的操作成功。

## Future TODO

- [ ] P0：定義可版本控制的 Show Script JSON schema（scene、line、pose、prop、sfx、duration、on_event、fallback；只接受允許的資源 ID）。
- [ ] P0：定義共用 Show State（show_id、cue_id、phase、last_action、event_id、deadline、budget、fallback）。
- [ ] P0：用合成腳本驗證既有 studio、OBS Browser Source 和 widgets/ai-host 的實際控制邊界；不改目前已完成元件的行為。
- [ ] P1：編劇產出一段三分鐘原創腳本，附來源追溯及素材授權，能通過 schema validation。
- [ ] P1：導播先做本機 dry run、事件排序、工具回執、重複事件去重、超時／失敗切回安全場景。
- [ ] P1：主播使用既有 VTube 固定腳本做完整離線彩排；平時不呼叫 LLM。
- [ ] P2：用 3 種合成突發事件驗證即興：觀眾提問、遊戲失敗、道具服務無回應。只對需語意回應的事件有限喚醒主播，控制事件由導播處理。
- [ ] P2：驗證失去模型或工具連線、惡意留言、重複事件、超額度，都能繼續安全腳本或停播，不會曝光金鑰，也不會自動發佈。
- [ ] P3：累積節目表演與互動成效，後續才加入社群、經紀和商務角色；真實直播、公開內容、第三方帳號的使用另行核准。

### 最小驗收

在離線測試中完成 3 分鐘節目，固定腳本不使用模型；導播執行已允許的畫面、角色、音效和道具指令，每一步都有回執；人工中止和上述合成突發事件通過；斷線時進入備援狀態。這是功能測試，不代表真人觀眾認為節目有趣或商業成功。

## 參考

- [COVER Careers](https://cover-corp.com/en/recruit/careers) — VTuber 內容製作、經營與支援的職能。
- [COVER — Talent Manager](https://coveredge.cover-corp.com/en/list/4071) — 經紀／人才管理的長期協作模式。
- [COVER — Creative Production](https://coveredge.cover-corp.com/en/list/1537) — 創意製作與直播技術支援。
- [Live Stream Producer](https://90seconds.com/creator/live-stream-producer/) — 從準備、排演、播出到後製的製作職能。

以上為依據公開職能所提出的 VTuber Kit 自己的未來架構，不表示 COVER 的內部 Agent 組織或目前 repo 已實作。
