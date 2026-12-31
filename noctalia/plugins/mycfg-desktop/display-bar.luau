--!nonstrict
-- Bar widget for Hyprland displays. All state and control live in mycfg-display;
-- this widget only renders a compact summary and opens the display panel.

local PANEL_ID = "xendr1a/mycfg-desktop:displays"
local HELPER = noctalia.expandPath("~/.local/bin/mycfg-display")
local STATE_KEY = "mycfg_displays_summary"

local summary = noctalia.state.get(STATE_KEY)
local running = false

local function renderWidget()
    local active = type(summary) == "table" and summary.active_label or nil
    local monitors = type(summary) == "table" and tonumber(summary.monitors) or nil
    local pending = type(summary) == "table" and summary.pending == true

    local text = active or "Displays"
    if monitors ~= nil then
        text = text .. " · " .. tostring(monitors)
    end
    local detail = active and ("Display profile: " .. active) or "Display manager"
    if monitors ~= nil then
        detail = detail .. " · " .. tostring(monitors) .. " connected"
    end
    if pending then
        detail = detail .. " · preview awaiting confirmation"
    end

    local children = {
        ui.glyph({
            name = pending and "clock" or "device-desktop",
            size = 15,
            color = pending and "primary" or "on_surface",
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
            text = text,
            fontSize = 11,
            fontWeight = "bold",
            color = "on_surface",
            maxLines = 1,
        }))
    end

    local container = barWidget.isVertical() and ui.column or ui.row
    barWidget.render(container({
        gap = 5,
        align = "center",
        paddingH = 4,
        paddingV = 2,
        tooltip = detail,
    }, children))
end

local function parseSummary(parsed)
    if type(parsed) ~= "table" or parsed.ok ~= true then
        return nil
    end
    local outputs = type(parsed.outputs) == "table" and parsed.outputs or {}
    local enabled = 0
    for _, item in ipairs(outputs) do
        if not item.disabled then
            enabled = enabled + 1
        end
    end
    return {
        active = parsed.active,
        active_label = parsed.active_label or parsed.active or "Custom",
        monitors = enabled > 0 and enabled or #outputs,
        connected = #outputs,
        pending = parsed.pending ~= nil,
    }
end

local function publish(parsed)
    local nextSummary = parseSummary(parsed)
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
    end, 3000)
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

noctalia.setUpdateInterval(15000)
renderWidget()
update()
