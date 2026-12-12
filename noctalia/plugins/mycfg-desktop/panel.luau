local helper = noctalia.expandPath("~/.local/bin/mycfg-desktop")
local pages = {
    display = { label = "Display", glyph = "device-desktop", commands = { "display-status" } },
    windows = { label = "Windows", glyph = "layout-grid", commands = { "layout-status" } },
    integration = { label = "Integration", glyph = "adjustments-horizontal", commands = { "portal-status", "mime-status" } },
    maintenance = { label = "Maintenance", glyph = "tool", commands = { "maintenance" } },
}
local page = "display"
local data, errors, choices = {}, {}, {}
local pending, message, messageError
local sequence, busy = 0, 0
local profileIndex, outputIndex, draft = 1, 1, nil
local selectActive = true
local fieldsVersion = 0
local layoutDraft, layoutManual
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

local function hz(millihertz)
    return decimal(millihertz / 1000, 3) .. " Hz"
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

local function loadDraft()
    local display = data["display-status"]
    if display and selectActive then
        for index, member in ipairs(display.profiles) do
            if member.name == display.active then profileIndex = index end
        end
        selectActive = false
    end
    if display and #display.profiles > 0 then profileIndex = math.clamp(profileIndex, 1, #display.profiles) end
    local profile = display and display.profiles[profileIndex]
    if profile then outputIndex = math.clamp(outputIndex, 1, #profile.outputs) end
    local output = profile and profile.outputs[outputIndex]
    draft = output and {
        enabled = output.enabled, refresh = output.refresh,
        scale = tostring(output.scale), position = output.x .. "," .. output.y,
    }
    fieldsVersion += 1
end

refresh = function()
    sequence += 1
    local request = sequence
    local commands = table.clone(pages[page].commands)
    if page ~= "display" then table.insert(commands, "display-status") end
    busy = #commands
    choices = {}
    for _, command in ipairs(commands) do
        errors[command] = nil
        query({ command }, function(result, err)
            if request ~= sequence then return end
            busy -= 1
            data[command], errors[command] = result, err
            if command == "display-status" then
                pending = result and result.pending
                loadDraft()
            elseif command == "layout-status" then
                layoutDraft = result and table.clone(result.settings) or nil
                layoutManual = result and result.manual or false
            end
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
    local rows = { heading("Current outputs") }
    if not result then return rows end
    local outputs = {}
    table.insert(outputs, detail("kanshi profile  " .. (result.active or "unknown")))
    for _, item in ipairs(result.outputs) do
        local value = item.name .. "  off"
        if item.current then
            local mode, logical = item.current, item.logical
            value = string.format("%s  %d×%d · %s · %s× · %d,%d · %s · VRR %s",
                item.name, mode.width, mode.height, hz(mode.refresh_rate), decimal(logical.scale, 6),
                logical.x or 0, logical.y or 0, logical.transform or "", item.vrr and "on" or "off")
        end
        table.insert(outputs, detail(value, "on_surface"))
    end
    table.insert(rows, card(outputs))
    if result.runtime_error then table.insert(rows, detail(result.runtime_error, "error")) end
    if result.config_error then table.insert(rows, detail(result.config_error, "error")) end
    if result.notice and not message then
        table.insert(rows, detail(result.notice.message, result.notice.error and "error" or nil))
    end
    if #result.profiles == 0 then return rows end
    if not result.synced and not pending then
        table.insert(rows, detail("Live config differs from My_config. Check Maintenance first.", "error"))
    end

    local profileNames = {}
    for _, profile in ipairs(result.profiles) do table.insert(profileNames, profile.name) end
    local profile = result.profiles[profileIndex]
    local output = profile.outputs[outputIndex]
    local outputNames = {}
    for _, member in ipairs(profile.outputs) do table.insert(outputNames, member.name) end
    local ready = busy == 0 and result.usable and result.synced and pending == nil
    local editable = ready and draft ~= nil
    local fields = {
        ui.row({ gap = 8 }, {
            select(profileNames, profileIndex, function(index)
                profileIndex, outputIndex = index, 1
                loadDraft()
                render()
            end, busy == 0, 174),
            select(outputNames, outputIndex, function(index)
                outputIndex = index
                loadDraft()
                render()
            end, busy == 0, 122),
            ui.spacer({ flexGrow = 1 }),
            detail(output.connected and "connected" or "not connected · known modes only"),
        }),
    }
    if draft then
        local rates, rateNames, rateIndex = {}, {}, 1
        for _, rate in ipairs(output.rates) do table.insert(rates, rate) end
        if not table.find(rates, output.refresh) then table.insert(rates, output.refresh) end
        for index, rate in ipairs(rates) do
            if rate == draft.refresh then rateIndex = index end
            table.insert(rateNames, hz(rate))
        end
        table.insert(fields, ui.row({ gap = 8, align = "center" }, {
            detail(string.format("%d×%d", output.width, output.height), "on_surface"),
            select(rateNames, rateIndex, function(index) draft.refresh = rates[index]; render() end,
                editable, 142),
            ui.spacer({ flexGrow = 1 }),
            detail("Enabled"),
            ui.toggle({ checked = draft.enabled, enabled = editable,
                onChange = function(value) draft.enabled = value == "true"; render() end }),
        }))
        table.insert(fields, ui.row({ gap = 12 }, {
            ui.column({ gap = 5 }, {
                detail("Scale"),
                ui.input({ key = "scale-" .. fieldsVersion, value = draft.scale, width = 130,
                    enabled = editable, controlSize = "sm",
                    onChange = function(value) draft.scale = value; render() end }),
            }),
            ui.column({ gap = 5 }, {
                detail("Position X,Y"),
                ui.input({ key = "position-" .. fieldsVersion, value = draft.position, width = 170,
                    enabled = editable, controlSize = "sm",
                    onChange = function(value) draft.position = value; render() end }),
            }),
        }))
        local changed = draft.enabled ~= output.enabled or draft.refresh ~= output.refresh
            or draft.scale ~= tostring(output.scale) or draft.position ~= output.x .. "," .. output.y
        table.insert(fields, ui.row({ gap = 8 }, {
            button("Preview change", function()
                perform({ "display-apply", result.revision, profile.name, output.name,
                    draft.enabled and "on" or "off", draft.refresh, draft.scale, "--position=" .. draft.position })
            end, editable and changed, "primary"),
            button("Restore previous", function() perform({ "display-restore", result.revision }) end,
                ready and result.can_restore == true, "outline"),
        }))
    end
    table.insert(rows, heading("Edit profile"))
    table.insert(rows, card(fields))
    return rows
end

local modeHints = {
    tiled = "New windows join the scrolling tiled layout.",
    floating = "New windows open floating and centered; drag them where you like.",
    maximized = "New windows open maximized in their column.",
    fullscreen = "New windows open fullscreen; leave with Mod+Shift+F.",
}

local function windowsPage()
    local result = data["layout-status"]
    local rows = {
        heading("New windows"),
        detail("Defaults for windows opened after saving. niri reloads the layout automatically."),
    }
    if not result then return rows end
    if not result.synced then
        table.insert(rows, detail("Live layout differs from My_config. Check Maintenance first.", "error"))
    end
    if result.manual then
        table.insert(rows, detail("The managed block in niri/mycfg-layout.kdl was edited by hand; "
            .. "revert it or edit it from a terminal.", "error"))
    end
    if not layoutDraft then return rows end
    local editable = busy == 0 and result.synced and not result.manual and not layoutManual
    local function choice(key, label, width)
        local values = result.options[key]
        local labels, index = {}, 1
        for position, item in ipairs(values) do
            table.insert(labels, item.label)
            if item.id == layoutDraft[key] then index = position end
        end
        return ui.row({ gap = 10, align = "center" }, {
            detail(label), ui.spacer({ flexGrow = 1 }),
            select(labels, index, function(position)
                layoutDraft[key] = values[position].id
                render()
            end, editable, width or 190),
        })
    end
    local fields = {
        choice("mode", "Open new windows as", 190),
        detail(modeHints[layoutDraft.mode] or ""),
        choice("align", "Column alignment", 190),
        detail(layoutDraft.align == "center"
            and "The focused column stays centered; single columns can center too."
            or "Columns rest at the left edge unless you scroll or center them."),
        choice("width", "Default column width", 190),
        ui.row({ gap = 10, align = "center" }, {
            detail("Center a single column"), ui.spacer({ flexGrow = 1 }),
            ui.toggle({ checked = layoutDraft["center-single"] == "on", enabled = editable,
                onChange = function(value)
                    layoutDraft["center-single"] = value == "true" and "on" or "off"
                    render()
                end }),
        }),
    }
    local changed = false
    for key, value in pairs(layoutDraft) do
        if result.settings[key] ~= value then changed = true end
    end
    table.insert(fields, ui.row({ gap = 8 }, {
        button("Save layout", function()
            local args = { "layout-set", result.revision }
            for _, key in ipairs({ "mode", "align", "width", "center-single" }) do
                table.insert(args, key .. "=" .. layoutDraft[key])
            end
            perform(args)
        end, editable and changed, "primary"),
        button("Restore previous", function() perform({ "layout-restore", result.revision }) end,
            busy == 0 and result.synced and result.can_restore == true, "outline", "arrow-back-up"),
    }))
    table.insert(rows, card(fields))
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
            heading("Application portals"),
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
        local state = "Portal status unknown; verify in the app"
        if portal.pending then
            state = "Pending · the Portal frontend loads it on its next start; verify in the app"
        elseif portal.restart_since_save then
            state = "The Portal started after the config was saved; verify in the app"
        end
        table.insert(rows, detail(state, "on_surface"))
        if portal.notice then table.insert(rows, detail(portal.notice, "error")) end
        if portal.requests then table.insert(rows, detail("Portal has an active request")) end
        if portal.sessions then table.insert(rows, detail("Portal has an active session")) end
        if portal.casts and portal.casts > 0 then
            table.insert(rows, detail("niri has " .. portal.casts .. " active cast(s)"))
        end
        for _, errorText in ipairs(portal.provider_errors) do table.insert(rows, detail(errorText, "error")) end
        if not portal.synced then table.insert(rows, detail("Portal config has drifted; check Maintenance.", "error")) end
        for _, item in ipairs(portal.interfaces) do
            local name = item.name
            local label = (name == "FileChooser" and "File chooser" or "Screen share") .. " · " .. name
            local configured = item.configured ~= "" and item.configured or ("follow " .. portal.default)
            local children = {
                heading(label),
                detail("Configured order  " .. configured),
                detail("Available  " .. (#item.available > 0 and table.concat(item.available, ", ") or "none")),
            }
            if name == "ScreenCast" then
                table.insert(children, detail(
                    "niri and GNOME support single-window capture. wlr is whole-screen only. "
                    .. "GNOME is the startup fallback and manual backup."))
            end
            local presets = {}
            local configuredPreset
            for _, preset in ipairs(item.presets or {}) do
                if preset.available then
                    table.insert(presets, { id = preset.id, label = preset.label .. "  " .. preset.sequence })
                    if preset.sequence == item.configured then configuredPreset = preset.id end
                else
                    table.insert(children, detail(preset.label .. " not selectable: missing " ..
                        table.concat(preset.missing, ", "), "error"))
                end
            end
            if #presets > 0 then
                table.insert(children, choiceRow(name .. "-preset", presets, configuredPreset,
                    function(value)
                        perform({ "portal-set", portal.revision, name, value })
                    end, busy == 0 and portal.synced))
            else
                local opts = {}
                for _, id in ipairs(item.available) do table.insert(opts, { id = id, label = id }) end
                local preferred
                for id in item.configured:gmatch("[^;]+") do
                    if table.find(item.available, id) then
                        preferred = id
                        break
                    end
                end
                table.insert(children, choiceRow(name, opts, item.configured:match("^([^;]+)"), function(value)
                    perform({ "portal-set", portal.revision, name, value })
                end, busy == 0 and portal.synced, preferred))
            end
            table.insert(rows, card(children))
        end
        table.insert(rows, ui.row({ gap = 8 }, {
            button("Restore latest Portal change", function()
                perform({ "portal-restore", portal.revision })
            end, busy == 0 and portal.can_restore == true, "outline"),
        }))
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
    local rows = {
        ui.row({ gap = 8 }, {
            button("Display rollback", function() navigate("display") end, busy == 0, "outline"),
            button("Portal rollback", function() navigate("integration") end, busy == 0, "outline"),
        }),
    }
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

local function secondsLeft()
    return math.max(0, math.ceil(pending.deadline - noctalia.nowMs() / 1000))
end

render = function()
    local tabs = {}
    for _, key in ipairs({ "display", "windows", "integration", "maintenance" }) do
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
    if pending then
        local token, remaining = pending.id, secondsLeft()
        table.insert(children, card({
            detail(remaining > 0 and "Unconfirmed display change · reverting in " .. remaining .. " s"
                or "Confirmation time is up; checking rollback state"),
            ui.row({ gap = 8 }, {
                button("Keep", function() perform({ "display-confirm", token }) end, remaining > 0 and busy == 0,
                    "primary"),
                button("Revert", function() perform({ "display-cancel", token }) end, busy == 0, "outline"),
            }),
        }))
    end
    if busy > 0 then table.insert(children, detail("Reading or applying settings…")) end
    if message then table.insert(children, detail(message, messageError and "error" or "primary")) end
    local views = {
        display = displayPage, windows = windowsPage,
        integration = integrationPage, maintenance = maintenancePage,
    }
    local content = views[page]()
    for _, command in ipairs(pages[page].commands) do
        if errors[command] then table.insert(content, 1, detail(errors[command], "error")) end
    end
    table.insert(children, ui.scroll({ key = page, flexGrow = 1, gap = 10 }, content))
    panel.render(ui.column({ flexGrow = 1, clip = true, padding = 16, gap = 10 }, children))
    panel.setWantsSecondTicks(pending ~= nil)
end

function onOpen(context)
    page = pages[context] and context or "display"
    message, messageError = nil, false
    selectActive, profileIndex, outputIndex = true, 1, 1
    layoutDraft, layoutManual = nil, false
    refresh()
end

function onClose()
    sequence += 1
    busy = 0
end

function update()
    if pending and secondsLeft() == 0 and busy == 0 then
        refresh()
    elseif pending then
        render()
    end
end
