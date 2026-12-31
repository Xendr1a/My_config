--!nonstrict
-- Control-center Home shortcut tile for displays. Noctalia v5.8 exposes no rich
-- card/slot in Control Center Home; plugin [[shortcut]] tiles are the official
-- extension point (icon + dynamic label + click), and click opens the full
-- display panel.

local tr = noctalia.tr
local strings = require("./i18n.luau")
local PANEL_ID = "xendr1a/mycfg-desktop:displays"
local HELPER = noctalia.expandPath("~/.local/bin/mycfg-display")
local STATE_KEY = "mycfg_displays_summary"

local summary = noctalia.state.get(STATE_KEY)
local running = false

local function render()
    if type(summary) == "table" and type(summary.active_label) == "string" then
        local count = tonumber(summary.monitors) or 0
        shortcut.setLabel(tr("shortcut.label", {
            profile = summary.active_label,
            count = tostring(count),
        }))
        shortcut.setIcon(type(summary.icon) == "string" and summary.icon or "device-desktop")
    else
        shortcut.setLabel(tr("shortcut.default"))
        shortcut.setIcon("device-desktop")
    end
    -- Keep the tile low-contrast in the Home grid instead of painting it as a
    -- toggled-on shortcut; it is an entry point, not an on/off state.
    shortcut.setActive(false)
    shortcut.setEnabled(true)
end

local function publish(parsed)
    local nextSummary = strings.summary(parsed)
    if nextSummary == nil then
        return
    end
    summary = nextSummary
    noctalia.state.set(STATE_KEY, nextSummary)
    render()
end

function update()
    if running then
        return
    end
    running = true
    local started = noctalia.runAsync({ HELPER, "status" }, function(result)
        running = false
        if result.timedOut then
            return
        end
        local parsed = noctalia.json.decode(result.stdout or "")
        publish(parsed)
    end, 4000)
    if not started then
        running = false
    end
end

noctalia.state.watch(STATE_KEY, function(value)
    if type(value) == "table" then
        summary = value
        render()
    end
end)

function onClick()
    noctalia.togglePanel(PANEL_ID)
end

function onRightClick()
    noctalia.togglePanel(PANEL_ID)
end

function onIpc(event, _payload)
    if event == "open" then
        onClick()
    elseif event == "refresh" then
        update()
    end
end

function onConfigChanged()
    render()
end

noctalia.setUpdateInterval(15000)
render()
update()
