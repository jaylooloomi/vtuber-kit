-- 給 watch.py --obs 用：每秒把 OBS 的進度寫進 logs/obs-status.json。只讀數字，不會開始或停止任何錄影、直播。
-- 裝法：OBS 的「工具 → 腳本」按 +，選這個檔案。不用設定。
-- 這支跑在 OBS 畫圖的那條執行緒上：畫面停住，檔案就跟著不更新，所以看守程式知道停了。
local obs = obslua
local path = script_path() .. "logs/obs-status.json"
local n = 0
local function write(s) obs.os_quick_write_utf8_file(path, s, #s, false) end
local function bytes(active, output)
  if not active then return 0 end
  local o = output()
  if o == nil then return 0 end
  local b = obs.obs_output_get_total_bytes(o)
  obs.obs_output_release(o)
  return tonumber(b)
end
local function tick()
  n = n + 1
  local rec, live = obs.obs_frontend_recording_active(), obs.obs_frontend_streaming_active()
  write(string.format('{"n":%d,"frames":%.0f,"rec":%s,"paused":%s,"rec_bytes":%.0f,"live":%s,"live_bytes":%.0f}', n, obs.obs_get_total_frames(),
    tostring(rec), tostring(obs.obs_frontend_recording_paused()), bytes(rec, obs.obs_frontend_get_recording_output), tostring(live), bytes(live, obs.obs_frontend_get_streaming_output)))
end
function script_description() return "AI 主持人看守用：每秒寫下畫格數和輸出大小，讓 watch.py --obs 發現 OBS 停住。只讀，不會開始錄影或直播。" end
function script_load() obs.os_mkdirs(script_path() .. "logs"); obs.timer_add(tick, 1000) end
function script_unload() obs.timer_remove(tick); write('{"closed":true}') end
