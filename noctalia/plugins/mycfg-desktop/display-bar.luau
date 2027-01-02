--!nonstrict
-- Bar widget for Hyprland displays. All state and control live in mycfg-display;
-- this widget stays a quiet icon + current-profile label and opens the panel.

local tr = noctalia.tr
local strings = require("./i18n.luau")
local PANEL_ID = "xendr1a/mycfg-desktop:displays"
local HELPER = noctalia.expandPath("~/.local/bin/mycfg-display")
local STATE_KEY = "mycfg_displays_summary"

local summary = noctalia.state.get(STATE_KEY)
local running = false

local function renderWidget()
    local active = type(summary) == "table" and summary.active_label or nil
    local monitors = type(summary) == "table" and tonumber(summary.monitors) or nil
    local connected = type(summary) == "table" and tonumber(summary.connected) or monitors
    local pending = type(summary) == "table" and summary.pending == true

    local detail = active and tr("bar.tooltip", { profile = active, connected = tostring(connected or 0) })
        or tr("bar.tooltip_default")
    if pending then
        detail = detail .. tr("bar.tooltip_pending")
    end

    local children = {
        ui.glyph({
            name = pending and "clock" or (type(summary) == "table" and summary.icon or "device-desktop"),
            size = 14,
            color = pending and "primary" or "on_surface_variant",
        }),
    }

    if barWidget.isVertical() then
        table.insert(children, ui.label({
            text = tostring(monitors or ""),
            fontSize = 9,
            color = "on_surface_variant",
            maxLines = 1,
        }))
    else
        table.insert(children, ui.label({
            text = active or tr("bar.default"),
            fontSize = 10,
            color = active and "on_surface_variant" or "on_surface",
            maxLines = 1,
        }))
    end

    local container = barWidget.isVertical() and ui.column or ui.row
    barWidget.render(container({
        gap = 4,
        align = "center",
        paddingH = 2,
        paddingV = 2,
        tooltip = detail,
    }, children))
end

local function publish(parsed)
    local nextSummary = strings.summary(parsed)
    if nextSummary == nil then
        return
    end
    summary = nextSummary
    noctalia.state.set(STATE_KEY, nextSummary)
    renderWidget()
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
        renderWidget()
    end
end)

function onClick()
    noctalia.togglePanel(PANEL_ID)
end

function onRightClick()
    noctalia.togglePanel(PANEL_ID)
end

function onConfigChanged()
    renderWidget()
end

noctalia.setUpdateInterval(30000)
renderWidget()
update()
