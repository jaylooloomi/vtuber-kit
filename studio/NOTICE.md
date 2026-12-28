# 面捕與嘴型技術來源

本工作室參考 [LangCore Live2D Studio 的公開技術說明](https://github.com/Misakago/langcore-live2d-studio/blob/ed9bac7d9dfe6778d2f4704fc6e0cacab9eafb78/README.md)，獨立實作 MediaPipe 人臉追蹤、[One Euro Filter](https://gery.casiez.net/1euro/) 逐通道平滑與麥克風音量嘴型。LangCore 程式採 AGPL-3.0，本目錄未複製其程式或角色。這裡將姿態矩陣與表情分數轉成水平、垂直、側傾、左右眼閉合、眉毛、張嘴、微笑及噘嘴控制值，並取音量與張嘴訊號中較大的值。

本機隨附 Google / The MediaPipe Authors 的下列檔案，依 [Apache License 2.0](vendor/mediapipe/LICENSE.txt) 發布。

- [@mediapipe/tasks-vision 0.10.22-rc.20250304](https://www.npmjs.com/package/@mediapipe/tasks-vision/v/0.10.22-rc.20250304) 的 vision_bundle.mjs 與 WASM 執行檔及載入器。
- [Face Landmarker float16 v1](https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task) 與 LangCore 使用的模型相同。

請使用 HTTPS 或 localhost 開啟。鏡頭與麥克風只在使用者啟用後擷取，影像及音訊在瀏覽器本機處理。再次點擊可停止裝置。部分 OBS 瀏覽器來源無法授權裝置，遇到此情況可使用一般瀏覽器並擷取視窗。
