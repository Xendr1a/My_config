-- Hyprland display integration for mycfg-display.
--
-- Profiles, hotplug, layout editing, preview/rollback and persistence are owned by
-- the Python mycfg-display tool + its Hyprland socket2 daemon.  This Lua module only
-- keeps the catch-all fallback monitor rule and forwards the existing lid-switch
-- binds and the legacy `monitors.cycle()/apply()` entry points to the CLI, so the
-- old My_config shortcut (Mod+P) and external callers keep working.

local M = {}

local function safe_profile(name)
    return type(name) == "string" and name:match("^[%w%._%-]+$") ~= nil
end

function M.cycle()
    hl.exec_cmd("mycfg-display cycle")
end

function M.apply(name)
    if not safe_profile(name) then
        return false, "invalid profile name"
    end
    hl.exec_cmd("mycfg-display apply " .. name)
    return true
end

function M.setup()
    -- Anything not covered by an explicit mycfg-display rule gets a sane default.
    hl.monitor({
        output = "",
        mode = "preferred",
        position = "auto",
        scale = "auto",
    })

    -- Preserve the previous My_config lid behaviour; policy lives in mycfg-display.
    hl.bind("switch:on:Lid Switch", hl.dsp.exec_cmd("mycfg-display lid close"), {
        locked = true,
        description = "Switch to External Only on Lid Close",
    })
    hl.bind("switch:off:Lid Switch", hl.dsp.exec_cmd("mycfg-display lid open"), {
        locked = true,
        description = "Restore Dual Display on Lid Open",
    })
end

return M
