local logo = "/usr/share/pixmaps/archlinux-logo.png"
local tr = noctalia.tr
local tooltip = tr("bar.tooltip_default") .. " · "
barWidget.setImage(logo, false, 16, 16)
barWidget.setText("")
barWidget.setTooltip(tooltip .. "unknown")
noctalia.setUpdateInterval(15000)

local currentLabel = nil
local running = false

function update()
    if running then return end
    running = noctalia.runAsync({ "mycfg-desktop", "display-status" }, function(result)
        running = false
        local label = "unknown"
        if result.exitCode == 0 and not result.timedOut and type(result.stdout) == "string" then
            local parsed = noctalia.json.decode(result.stdout)
            if type(parsed) == "table" and parsed.ok == true then
                label = parsed.active_label or parsed.active or "custom layout"
            end
        end
        if label == currentLabel then return end
        currentLabel = label
        barWidget.setTooltip(tooltip .. label)
    end, 1500)
end

function onClick()
    noctalia.togglePanel("xendr1a/mycfg-desktop:panel")
end
