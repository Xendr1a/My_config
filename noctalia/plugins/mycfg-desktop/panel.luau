local helper = noctalia.expandPath("~/.local/bin/mycfg-desktop")
local pages = {
    display = { label = "Display", glyph = "device-desktop", commands = { "display-status" } },
    integration = { label = "Integration", glyph = "adjustments-horizontal", commands = { "portal-status", "mime-status" } },
    maintenance = { label = "Maintenance", glyph = "tool", commands = { "maintenance" } },
}
local page = "display"
local data, errors, choices = {}, {}, {}
local message, messageError
local sequence, busy = 0, 0
local render, refresh

local function text(value, props)
    props = props or {}
    props.text = value
    return ui.label(props)
end

local function heading(value)
    return text(value, { fontSize = 15, fontWeight = "semibold" })
end

local function detail(value, color)
    return text(value, { color = color or "on_surface_variant", maxWidth = 580, maxLines = 5 })
end

local function card(children)
    return ui.column({ padding = 12, radius = 12, gap = 8, fill = "surface_container" }, children)
end

local function button(label, action, enabled, variant, glyph)
    return ui.button({
        text = label, onClick = action, enabled = enabled ~= false,
        variant = variant or "default", glyph = glyph, controlSize = "sm",
    })
end

local function select(values, selected, change, enabled, width)
    return ui.select({
        options = values, selectedIndex = selected - 1, width = width,
        controlSize = "sm", enabled = enabled,
        onChange = function(index)
            local choice = tonumber(index)
            if choice and values[choice + 1] then change(choice + 1) end
        end,
    })
end

local function decimal(value, precision)
    return (string.format("%." .. precision .. "f", value):gsub("0+$", ""):gsub("%.$", ""))
end

local function query(args, callback)
    local argv = { helper }
    for _, arg in ipairs(args) do table.insert(argv, tostring(arg)) end
    local started = noctalia.runAsync(argv, function(result)
        if result.timedOut then
            callback(nil, "Desktop command timed out")
            return
        end
        if result.stdoutTruncated then
            callback(nil, "Output too long; run " .. args[1] .. " in a terminal")
            return
        end
        local parsed = noctalia.json.decode(result.stdout)
        if type(parsed) == "table" and parsed.ok == true then
            callback(parsed, nil)
        else
            local errorText = type(parsed) == "table" and parsed.error or result.stderr
            callback(nil, type(errorText) == "string" and errorText ~= "" and errorText
                or "The desktop command returned no result")
        end
    end, 15000)
    if not started then callback(nil, "Cannot start the desktop command") end
end

refresh = function()
    sequence += 1
    local request = sequence
    local commands = table.clone(pages[page].commands)
    busy = #commands
    choices = {}
    for _, command in ipairs(commands) do
        errors[command] = nil
        query({ command }, function(result, err)
            if request ~= sequence then return end
            busy -= 1
            data[command], errors[command] = result, err
            render()
        end)
    end
    render()
end

local function perform(args)
    if busy ~= 0 then return end
    local request = sequence
    busy = 1
    message = nil
    render()
    query(args, function(result, err)
        if request ~= sequence then return end
        message, messageError = err or result.message, err ~= nil
        refresh()
    end)
end

local function navigate(target)
    if busy ~= 0 then return end
    page = target
    message, messageError = nil, false
    refresh()
end

local function displayPage()
    local result = data["display-status"]
    local rows = { heading("Live outputs") }
    if not result then return rows end
    local outputs = {
        detail("Active profile  " .. (result.active_label or result.active or "unknown"), "on_surface"),
    }
    if result.layout and result.layout ~= "" then
        local wsLabel = result.workspace and result.workspace.name and result.workspace.name ~= ""
            and (" (workspace " .. tostring(result.workspace.name) .. ")") or ""
        table.insert(outputs, detail("Workspace layout  " .. result.layout .. wsLabel))
    end
    for _, item in ipairs(result.outputs or {}) do
        local value
        if item.disabled then
            value = item.name .. "  disabled"
        else
            value = string.format("%s  %d×%d · %s Hz · %s× · %d,%d · VRR %s",
                item.name, item.width or 0, item.height or 0, decimal(item.refresh or 0, 3),
                decimal(item.scale or 1, 6), item.x or 0, item.y or 0, item.vrr and "on" or "off")
        end
        table.insert(outputs, detail(value, "on_surface"))
    end
    table.insert(rows, card(outputs))

    local usable = result.usable or {}
    if #usable > 0 then
        local actions = {}
        for _, item in ipairs(usable) do
            local isActive = item.name == result.active
            table.insert(actions, button(item.label, function()
                perform({ "display-switch", item.name })
            end, busy == 0 and not isActive, isActive and "primary" or "outline"))
        end
        table.insert(rows, heading("Switch display profile"))
        table.insert(actions, button("Open display manager", function()
            noctalia.runAsync({ "mycfg-display-gui" }, function(result)
                if result.exitCode ~= 0 then noctalia.notifyError("Cannot open display manager", result.stderr) end
            end)
        end, true, "outline", "monitor"))
        table.insert(rows, card({
            detail("Profiles managed by mycfg-display (profiles.json). Press Mod+P to cycle; open the full app for drag layout, editing and rollback preview."),
            ui.row({ gap = 8 }, actions),
        }))
    end
    return rows
end

local function choiceRow(key, options, configured, save, enabled, preferred, matches)
    if #options == 0 then return detail("No installed candidates") end
    local index = choices[key] or 1
    local selected = preferred or configured
    local labels = {}
    for i, item in ipairs(options) do
        table.insert(labels, item.label)
        if not choices[key] and selected == item.id then index = i end
    end
    local unchanged
    if matches then
        unchanged = matches(options[index].id)
    end
    if unchanged == nil then
        unchanged = options[index].id == configured
    end
    return ui.row({ gap = 8, align = "center" }, {
        select(labels, index, function(value) choices[key] = value; render() end, enabled, 270),
        button("Save", function() save(options[index].id) end, enabled and not unchanged,
            "primary"),
    })
end

local function integrationPage()
    local rows = {
        ui.row({ gap = 8, align = "center" }, {
            heading("Hyprland portals"),
            ui.spacer({ flexGrow = 1 }),
            button("Theme settings", function()
                noctalia.runAsync({ "noctalia", "msg", "settings-open", "appearance" }, function(result)
                    if result.exitCode ~= 0 then noctalia.notifyError("Cannot open theme settings", result.stderr) end
                end)
            end, true, "outline", "palette"),
        }),
    }
    local portal = data["portal-status"]
    if portal then
        local statusText = "Portal daemon  unknown"
        if portal.running == true then
            statusText = "Portal daemon  running"
        elseif portal.running == false then
            statusText = "Portal daemon  not running"
        end
        local portalRows = {
            detail(statusText, "on_surface"),
            detail("Default route  " .. (portal.default ~= "" and portal.default or "none")),
        }
        if portal.requests then table.insert(portalRows, detail("Active portal request")) end
        if portal.sessions then table.insert(portalRows, detail("Active portal session")) end
        if not portal.synced then
            table.insert(portalRows, detail("Portal config differs from dotfiles; check Maintenance.", "error"))
        end
        for _, errorText in ipairs(portal.provider_errors or {}) do
            table.insert(portalRows, detail(errorText, "error"))
        end
        for _, item in ipairs(portal.interfaces or {}) do
            local configured = item.configured ~= "" and item.configured or ("follow " .. (portal.default or ""))
            local available = #item.available > 0 and table.concat(item.available, ", ") or "none"
            table.insert(portalRows, detail(item.name .. "  " .. configured .. "  (installed: " .. available .. ")", "on_surface"))
        end
        table.insert(rows, card(portalRows))
    end
    table.insert(rows, heading("Default applications"))
    local mime = data["mime-status"]
    if mime then
        for _, item in ipairs(mime.types) do
            local name = item.name
            local children = {
                heading(item.label), detail(item.current ~= "" and item.current or "Not configured"),
            }
            for _, current in ipairs(item.currents or {}) do
                if current.mime ~= name then
                    table.insert(children, detail(current.mime .. "  " ..
                        (current.current ~= "" and current.current or "Not configured")))
                end
            end
            local function allCurrent(app)
                local currents = item.currents or {}
                if #currents <= 1 then return nil end
                for _, current in ipairs(currents) do
                    if current.current ~= app then return false end
                end
                return true
            end
            table.insert(children, choiceRow(name, item.available, item.current, function(value)
                perform({ "mime-set", mime.revision, name, value })
            end, busy == 0, nil, allCurrent))
            table.insert(rows, card(children))
        end
    end
    return rows
end

local function maintenancePage()
    local rows = {}
    local result = data.maintenance
    if result then
        for _, check in ipairs(result.checks) do
            local state = check.state == "ok" and "OK" or check.state == "attention" and "Attention" or "Error"
            local children = {
                ui.row({ gap = 10, align = "center" }, {
                    heading(check.name), ui.spacer({ flexGrow = 1 }),
                    detail(state, check.state == "error" and "error" or "primary"),
                }),
            }
            for _, line in ipairs(string.split(check.text, "\n")) do
                if line ~= "" then table.insert(children, detail(line)) end
            end
            table.insert(rows, card(children))
        end
    end
    return rows
end

render = function()
    local tabs = {}
    for _, key in ipairs({ "display", "integration", "maintenance" }) do
        table.insert(tabs, button(pages[key].label, function() navigate(key) end, busy == 0,
            page == key and "primary" or "ghost", pages[key].glyph))
    end
    local children = {
        ui.row({ gap = 8, align = "center" }, {
            ui.glyph({ name = "adjustments-horizontal", size = 19, color = "primary" }),
            text("Desktop", { fontSize = 19, fontWeight = "bold" }),
            ui.spacer({ flexGrow = 1 }),
            button("Refresh", function() refresh() end, busy == 0, "ghost", "refresh"),
            ui.button({ glyph = "x", onClick = function() panel.close() end, variant = "ghost", controlSize = "sm",
                tooltip = "Close" }),
        }),
        ui.row({ gap = 5 }, tabs),
    }
    if busy > 0 then table.insert(children, detail("Reading or applying settings…")) end
    if message then table.insert(children, detail(message, messageError and "error" or "primary")) end
    local views = {
        display = displayPage,
        integration = integrationPage,
        maintenance = maintenancePage,
    }
    local content = views[page]()
    for _, command in ipairs(pages[page].commands) do
        if errors[command] then table.insert(content, 1, detail(errors[command], "error")) end
    end
    table.insert(children, ui.scroll({ key = page, flexGrow = 1, gap = 10 }, content))
    panel.render(ui.column({ flexGrow = 1, clip = true, padding = 16, gap = 10 }, children))
end

function onOpen(context)
    page = pages[context] and context or "display"
    message, messageError = nil, false
    refresh()
end

function onClose()
    sequence += 1
    busy = 0
end
