-- Native Hyprland 0.57 Lua display profile manager (kanshi retired in Phase 3)
-- eDP-1 uses scale 1.25; every profile and scale below is the single source of truth.
--   mobile:             eDP-1 @ 0x0 (VRR)
--   docked-dp1:         DP-1 @ 0x0, eDP-1 disabled (default when DP-1 connected)
--   docked-dp1-dual:    DP-1 @ 0x0, eDP-1 @ 2560x0 (VRR)
--   docked-dp2:         DP-2 @ 0x0, eDP-1 @ 2560x0 (VRR) (default when DP-2 connected)
--   docked-dp2-external: DP-2 @ 0x0, eDP-1 disabled

local M = {}

local EDP_BASE = {
    output = "eDP-1",
    mode = "2240x1400@60.002",
    scale = 1.25,
    vrr = 1,
}

local DP1_BASE = {
    output = "DP-1",
    mode = "2560x1440@200.000",
    position = "0x0",
    scale = 1,
    vrr = 0,
}

local DP2_BASE = {
    output = "DP-2",
    mode = "2560x1440@200.000",
    position = "0x0",
    scale = 1,
    vrr = 0,
}

local PROFILES = {
    mobile = {
        label = "Built-in eDP-1 (mobile)",
        focus = "eDP-1",
        outputs = {
            { output = EDP_BASE.output, disabled = false, mode = EDP_BASE.mode, position = "0x0", scale = EDP_BASE.scale, vrr = EDP_BASE.vrr },
        },
    },
    ["docked-dp1"] = {
        label = "External DP-1 (docked-dp1)",
        focus = "DP-1",
        outputs = {
            { output = DP1_BASE.output, disabled = false, mode = DP1_BASE.mode, position = DP1_BASE.position, scale = DP1_BASE.scale, vrr = DP1_BASE.vrr },
            { output = EDP_BASE.output, disabled = true },
        },
    },
    ["docked-dp1-dual"] = {
        label = "Dual DP-1 + eDP-1 (docked-dp1-dual)",
        focus = "DP-1",
        outputs = {
            { output = DP1_BASE.output, disabled = false, mode = DP1_BASE.mode, position = DP1_BASE.position, scale = DP1_BASE.scale, vrr = DP1_BASE.vrr },
            { output = EDP_BASE.output, disabled = false, mode = EDP_BASE.mode, position = "2560x0", scale = EDP_BASE.scale, vrr = EDP_BASE.vrr },
        },
    },
    ["docked-dp2"] = {
        label = "Dual DP-2 + eDP-1 (docked-dp2)",
        focus = "DP-2",
        outputs = {
            { output = DP2_BASE.output, disabled = false, mode = DP2_BASE.mode, position = DP2_BASE.position, scale = DP2_BASE.scale, vrr = DP2_BASE.vrr },
            { output = EDP_BASE.output, disabled = false, mode = EDP_BASE.mode, position = "2560x0", scale = EDP_BASE.scale, vrr = EDP_BASE.vrr },
        },
    },
    ["docked-dp2-external"] = {
        label = "External DP-2 (docked-dp2-external)",
        focus = "DP-2",
        outputs = {
            { output = DP2_BASE.output, disabled = false, mode = DP2_BASE.mode, position = DP2_BASE.position, scale = DP2_BASE.scale, vrr = DP2_BASE.vrr },
            { output = EDP_BASE.output, disabled = true },
        },
    },
}

local TOPOLOGY_PROFILES = {
    dp1 = { "docked-dp1", "docked-dp1-dual" },
    dp2 = { "docked-dp2", "docked-dp2-external" },
    mobile = { "mobile" },
}

local applying = false
local last_topology = nil
local current_profile = nil
local pending_timer = nil

local function cancel_pending_reconcile()
    if pending_timer ~= nil then
        pcall(function()
            pending_timer:set_enabled(false)
        end)
        pending_timer = nil
    end
end

local function detect_topology(exclude_name)
    local ok, list = pcall(hl.get_monitors, { all = true })
    if not ok or type(list) ~= "table" then
        ok, list = pcall(hl.get_monitors)
    end
    local present = {}
    local count = 0
    if ok and type(list) == "table" then
        for _, mon in ipairs(list) do
            if mon and mon.name and mon.name ~= exclude_name then
                if not present[mon.name] then
                    count = count + 1
                end
                present[mon.name] = true
            end
        end
    end
    if present["DP-1"] then
        return "dp1", count
    elseif present["DP-2"] then
        return "dp2", count
    end
    return "mobile", count
end

local function apply_profile(name, notify)
    local spec = PROFILES[name]
    if not spec then
        return false
    end
    applying = true
    local ok, err = pcall(function()
        for _, out in ipairs(spec.outputs) do
            hl.monitor(out)
        end
    end)
    applying = false
    if not ok then
        return false, err
    end
    current_profile = name
    if spec.focus then
        local ok_mon, mon = pcall(hl.get_monitor, spec.focus)
        if ok_mon and mon ~= nil then
            pcall(function()
                hl.dispatch(hl.dsp.focus({ monitor = spec.focus }))
            end)
        end
    end
    if notify then
        hl.exec_cmd("noctalia msg notification-show 'Display Profile' '" .. spec.label .. "'")
    end
    return true
end

local function reconcile(force, exclude_name)
    if applying then
        return
    end
    local topology, count = detect_topology(exclude_name)
    if count == 0 then
        return
    end
    if not force and topology == last_topology and current_profile ~= nil then
        return
    end
    last_topology = topology
    local candidates = TOPOLOGY_PROFILES[topology] or TOPOLOGY_PROFILES.mobile
    apply_profile(candidates[1], false)
end

local function schedule_reconcile(delay_ms, fallback_exclude_name)
    cancel_pending_reconcile()
    if type(hl.timer) ~= "function" then
        reconcile(false, fallback_exclude_name)
        return
    end
    local timer_handle = nil
    timer_handle = hl.timer(function()
        if pending_timer == timer_handle then
            pending_timer = nil
        end
        reconcile(false, fallback_exclude_name)
    end, {
        timeout = delay_ms,
        type = "oneshot",
    })
    pending_timer = timer_handle
end

function M.apply(name)
    if applying then
        return false, "already applying"
    end
    if type(name) ~= "string" or not PROFILES[name] then
        return false, "unknown profile: " .. tostring(name)
    end
    cancel_pending_reconcile()
    local topology, count = detect_topology(nil)
    local candidates = TOPOLOGY_PROFILES[topology] or TOPOLOGY_PROFILES.mobile
    if count > 0 then
        local allowed = false
        for _, candidate in ipairs(candidates) do
            if candidate == name then
                allowed = true
                break
            end
        end
        if not allowed then
            return false, "profile " .. name .. " does not match connected outputs"
        end
    end
    last_topology = topology
    return apply_profile(name, true)
end

function M.cycle()
    if applying then
        return
    end
    cancel_pending_reconcile()
    local topology = detect_topology(nil)
    last_topology = topology
    local candidates = TOPOLOGY_PROFILES[topology] or TOPOLOGY_PROFILES.mobile
    if #candidates <= 1 then
        local only = candidates[1]
        if current_profile ~= only then
            apply_profile(only, true)
        else
            hl.exec_cmd("noctalia msg notification-show 'Display Profile' '" .. PROFILES[only].label .. " (only profile)'")
        end
        return
    end
    local next_idx = 1
    for i, name in ipairs(candidates) do
        if name == current_profile then
            next_idx = (i % #candidates) + 1
            break
        end
    end
    apply_profile(candidates[next_idx], true)
end

function M.setup()
    -- Fallback rule for any unknown external monitor (HDMI / projector / dock)
    hl.monitor({
        output = "",
        mode = "preferred",
        position = "auto",
        scale = "auto",
    })

    -- Initial apply (works on reload and when monitors are already enumerated)
    cancel_pending_reconcile()
    reconcile(true, nil)

    hl.on("hyprland.start", function()
        cancel_pending_reconcile()
        reconcile(true, nil)
    end)

    hl.on("monitor.added", function(mon)
        if applying then
            return
        end
        -- Debounce 300ms and cancel any pending monitor.removed timer:
        -- if DP-1 returned during DPMS wake, topology == last_topology so reconcile is a no-op
        -- and eDP-1 is never flashed on/off.
        schedule_reconcile(300, nil)
    end)

    hl.on("monitor.removed", function(mon)
        if applying then
            return
        end
        local removed = mon and mon.name or nil
        -- Debounce 1500ms so brief DPMS-wake DisplayPort HPD drops never synchronously
        -- toggle eDP-1 on and off (prevents wl_registry global wl_output race crashes).
        schedule_reconcile(1500, removed)
    end)
end

return M
