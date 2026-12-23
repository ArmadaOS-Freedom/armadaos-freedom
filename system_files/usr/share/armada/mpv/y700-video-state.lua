-- SPDX-FileCopyrightText: 2026 bobsixsixsix-boop
-- SPDX-License-Identifier: GPL-3.0-or-later
-- Source: https://github.com/bobsixsixsix-boop/Y700-Next/blob/c7c2b16381164e81e3abfc7f0860e949818f48f4/linux/display/refresh-auto/y700-video-state.lua
-- Freedom opt-in: mpv --script=/usr/share/armada/mpv/y700-video-state.lua VIDEO

-- y700-video-state.lua (v4): standalone mpv's playback state for y700-refresh-auto, same format as the
-- wiliwili patch: $XDG_RUNTIME_DIR/y700-video/mpv-<pid>, rewritten (tmp + rename) on change, with bounded retries for failed writes.
--   pid and /proc start time, focused, playing (file loaded, video output up, not paused, not at EOF, not idle)  fullscreen  osd (always 0: mpv's
--   OSC visibility is not observable; a touch sends the panel back to the base anyway)  danmaku=0
--   fps = effective fps = (container-fps, else ONE rounded sample of estimated-vf-fps taken 1.5 s into the video track) x speed
--   (estimated-vf-fps changes on nearly every frame and is not observed: that rewrote the file ~30 times a second)
-- This script is for standalone mpv.
local utils = require "mp.utils"
local rt = os.getenv("XDG_RUNTIME_DIR")
if not rt or rt == "" then return end
local dir = rt .. "/y700-video"

local pid = utils.getpid()
local function process_start_time()
    local f = io.open("/proc/self/stat", "r")
    if not f then return nil end
    local line = f:read("*a")
    f:close()
    local fields = line and line:match("^%d+ %(.*%) (.+)$")
    if not fields then return nil end
    -- The process name can contain spaces or parentheses. Field 22 is the
    -- twentieth token after that name.
    local n = 0
    for value in fields:gmatch("%S+") do
        n = n + 1
        if n == 20 and value:match("^%d+$") then return value end
    end
end
local starttime = process_start_time()
if not starttime then return end
mp.command_native({name = "subprocess", args = {"mkdir", "-p", "-m", "700", dir}, playback_only = false})
local path, tmp = dir .. "/mpv-" .. pid, dir .. "/mpv-" .. pid .. ".tmp"
local last, est, est_timer = "", nil, nil

local retry_delays = {0.25, 1, 3}
local retry_timer, pending, failures = nil, nil, 0
local stopped, ended = false, false
local track_id

local function positive_fps(name)
    local f = mp.get_property_native(name)
    if type(f) == "number" and f > 0 and f < math.huge then return f end
    return nil
end

local function fps()
    if ended then return 0 end
    local f = positive_fps("container-fps") or est or 0
    return f * (mp.get_property_native("speed") or 1)
end

local function cancel_retry()
    if retry_timer then retry_timer:kill(); retry_timer = nil end
    pending, failures = nil, 0
end

-- A buffered write can fail at close. Only rename a complete file; on error
-- leave the previously published state intact for the reader.
local function replace_state(s)
    local f = io.open(tmp, "w")
    if not f then return false end
    local written = f:write(s)
    local closed = f:close()
    if written and closed and os.rename(tmp, path) then return true end
    os.remove(tmp)
    return false
end

local function publish()
    if stopped then return end
    local playing = not ended and not mp.get_property_native("idle-active") and not mp.get_property_native("pause")
        and not mp.get_property_native("eof-reached") and not mp.get_property_native("paused-for-cache")
        and mp.get_property_native("vo-configured")
        and mp.get_property_native("current-tracks/video") ~= nil
    local s = string.format("pid=%d\nstarttime_ticks=%s\nplaying=%d\nfullscreen=%d\nfocused=%d\nosd=0\ndanmaku=0\nfps=%.3f\n", pid, starttime,
        playing and 1 or 0, mp.get_property_native("fullscreen") and 1 or 0,
        mp.get_property_native("focused") and 1 or 0, fps())
    if s == last then
        cancel_retry()
        return
    end
    if s ~= pending then
        cancel_retry()
        pending = s
    end
    if retry_timer then return end
    if replace_state(s) then
        last = s
        cancel_retry()
        return
    end

    failures = failures + 1
    local delay = retry_delays[failures]
    if not delay then
        -- A later property event can try again, but keep no timer alive.
        os.remove(path)
        last = ""
        mp.msg.warn("y700: playback state update failed after retries")
        cancel_retry()
        return
    end
    retry_timer = mp.add_timeout(delay, function()
        retry_timer = nil
        publish() -- resample; a pause or file change can supersede the failed write
    end)
end

for _, p in ipairs({"pause", "fullscreen", "focused", "idle-active", "eof-reached", "paused-for-cache", "container-fps", "speed", "vo-configured"}) do
    mp.observe_property(p, "native", publish)
end
local function clear_estimate()
    if est_timer then est_timer:kill(); est_timer = nil end
    est = nil
end

local function video_track()
    local track = mp.get_property_native("current-tracks/video")
    if type(track) == "table" then return track.id or true end
    return track
end

local function update_track(new_file)
    if stopped or ended then return end
    local id = video_track()
    if not new_file and id == track_id then return end
    track_id = id
    clear_estimate()
    publish()
    if id and not positive_fps("container-fps") then
        est_timer = mp.add_timeout(1.5, function()
            est_timer = nil
            if stopped or ended or id ~= video_track() or positive_fps("container-fps") then return end
            local e = positive_fps("estimated-vf-fps")
            if e then est = math.floor(e + 0.5); publish() end
        end)
    end
end

-- VO can stay configured across a track change. Ignore metadata updates
-- for the same track, but do not reuse a rate from another track or file.
mp.observe_property("current-tracks/video", "native", function() update_track(false) end)
mp.register_event("file-loaded", function()
    ended = false
    update_track(true)
end)
mp.register_event("end-file", function()
    -- While the next file buffers, old VO properties can still be readable.
    ended, track_id = true, nil
    clear_estimate()
    publish()
end)
mp.register_event("shutdown", function()
    stopped = true
    cancel_retry()
    clear_estimate()
    os.remove(path)
end)
