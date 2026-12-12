local logo = "/usr/share/pixmaps/archlinux-logo.png"
local tooltip = "Desktop · Display profile: "
barWidget.setImage(logo, false, 16, 16)
barWidget.setText("")
barWidget.setTooltip(tooltip .. "unknown")
noctalia.setUpdateInterval(2000)

local profiles = {
    mobile = "Built-in eDP-1",
    ["docked-dp1"] = "External DP-1",
    ["docked-dp2"] = "Dual DP-2",
    ["docked-dp1-dual"] = "Dual DP-1",
    ["docked-dp2-external"] = "External DP-2",
}
local currentProfile = nil
local running = false

function update()
    if running then return end
    running = noctalia.runAsync({ "env", "LC_ALL=C", "kanshictl", "status" }, function(result)
        running = false
        local profile = result.exitCode == 0 and not result.timedOut
            and result.stdout:match("^Current profile: ([%w_-]+)%s*$")
            or nil
        if profile == currentProfile then return end
        currentProfile = profile
        barWidget.setTooltip(tooltip .. (profiles[profile] or profile or "unknown"))
    end, 1500)
end

function onClick()
    noctalia.togglePanel("mycfg/desktop:panel")
end
