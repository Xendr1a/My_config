--!nonstrict
-- Noctalia display panel backed by mycfg-display (Hyprland 0.57 Lua).
-- Draft edits are local until Preview; every apply goes through the CLI's
-- independent watcher rollback, so closing/crashing the panel cannot leave
-- the screens in a bad layout.

local tr = noctalia.tr
local strings = require("./i18n.luau")
local HELPER = noctalia.expandPath("~/.local/bin/mycfg-display")
local PANEL_ID = "xendr1a/mycfg-desktop:displays"
local DRAG_TYPE = "mycfg-monitor"
local PREVIEW_SECONDS = 20
local STATE_KEY = "mycfg_displays_summary"

local ROTATIONS = {
    { value = 0, key = "rotation.normal" },
    { value = 1, key = "rotation.r90" },
    { value = 2, key = "rotation.r180" },
    { value = 3, key = "rotation.r270" },
    { value = 4, key = "rotation.flipped" },
    { value = 5, key = "rotation.flipped90" },
    { value = 6, key = "rotation.flipped180" },
    { value = 7, key = "rotation.flipped270" },
}

local data = nil
local draft = {}
local selectedPort = nil
local page = "displays"
local busy = false
local loading = false
local message, messageError = nil, false
local pending = nil
local pendingRemaining = 0
local dirty = false
local advancedOpen = false
local deleteConfirm = nil
local saveName, saveLabel = "", ""
local saveEpoch = 0
local sequence = 0
local summaryEncoded = nil
local render
local refresh

local function nowSeconds()
    return tonumber(noctalia.formatTime("%s")) or os.time()
end

local function copy(value)
    if type(value) ~= "table" then
        return value
    end
    local out = {}
    for key, item in pairs(value) do
        out[key] = copy(item)
    end
    return out
end

local function trimNumber(value, digits)
    local text = string.format("%." .. digits .. "f", tonumber(value) or 0)
    text = text:gsub("0+$", "")
    text = text:gsub("%.$", "")
    return text
end

local function formatHz(value)
    return trimNumber(value, 2) .. " Hz"
end

local function formatScale(value)
    return trimNumber(value, 2) .. "×"
end

local function parseMode(text)
    if type(text) ~= "string" then
        return nil
    end
    local width, height, refresh = text:match("^(%d+)x(%d+)@([%d%.]+)$")
    if width == nil or height == nil or refresh == nil then
        return nil
    end
    return { width = tonumber(width), height = tonumber(height), refresh = tonumber(refresh) }
end

local function formatMode(width, height, refresh)
    return string.format("%dx%d@%s", math.floor(width), math.floor(height), trimNumber(refresh, 3))
end

local function outputs()
    if type(data) ~= "table" or type(data.outputs) ~= "table" then
        return {}
    end
    return data.outputs
end

local function outputByPort(port)
    for _, output in ipairs(outputs()) do
        if output.name == port then
            return output
        end
    end
    return nil
end

local function modeDims(output, spec)
    spec = spec or {}
    local mode = type(spec.mode) == "string" and spec.mode or "preferred"
    local parsed = parseMode(mode)
    if parsed ~= nil then
        return parsed.width, parsed.height, parsed.refresh
    end
    local available = type(output.available_modes) == "table" and output.available_modes or {}
    if mode == "highres" or mode == "highrr" or mode == "maxwidth" then
        local best = nil
        for _, item in ipairs(available) do
            if best == nil then
                best = item
            elseif mode == "highrr" and (item.refresh or 0) > (best.refresh or 0) then
                best = item
            elseif mode == "highres" and item.width * item.height > best.width * best.height then
                best = item
            elseif mode == "maxwidth" and (item.width or 0) > (best.width or 0) then
                best = item
            end
        end
        if best ~= nil then
            return best.width, best.height, best.refresh or 0
        end
    end
    if (output.width or 0) > 0 and (output.height or 0) > 0 then
        return output.width, output.height, output.refresh or 0
    end
    if #available > 0 then
        return available[1].width, available[1].height, available[1].refresh or 0
    end
    return 1920, 1080, 60
end

local function logicalSize(output, spec)
    local width, height = modeDims(output, spec)
    local scale = tonumber((spec or {}).scale) or tonumber(output.scale) or 1
    if scale <= 0 then
        scale = 1
    end
    local logicalWidth = math.floor(width / scale + 0.5)
    local logicalHeight = math.floor(height / scale + 0.5)
    local transform = tonumber((spec or {}).transform) or 0
    if transform == 1 or transform == 3 or transform == 5 or transform == 7 then
        logicalWidth, logicalHeight = logicalHeight, logicalWidth
    end
    return math.max(logicalWidth, 1), math.max(logicalHeight, 1)
end

local function enabledCount()
    local count = 0
    for _, output in ipairs(outputs()) do
        local spec = draft[output.name]
        if spec and spec.enabled then
            count = count + 1
        end
    end
    return count
end

local function syncDraftFromLive()
    draft = {}
    local live = type(data) == "table" and type(data.live_layout) == "table" and data.live_layout or {}
    for _, output in ipairs(outputs()) do
        local source = live[output.name]
        local spec
        if type(source) == "table" then
            spec = copy(source)
        else
            local width, height, refresh = modeDims(output, { mode = "preferred" })
            spec = {
                enabled = not output.disabled,
                mode = (not output.disabled and (output.width or 0) > 0) and formatMode(width, height, refresh) or "preferred",
                scale = tonumber(output.scale) or 1,
                transform = tonumber(output.transform) or 0,
                x = tonumber(output.x) or 0,
                y = tonumber(output.y) or 0,
                vrr = output.vrr == true,
                mirror = output.mirror_of,
            }
        end
        spec.enabled = spec.enabled ~= false
        spec.mode = type(spec.mode) == "string" and spec.mode or "preferred"
        spec.scale = tonumber(spec.scale) or 1
        spec.transform = tonumber(spec.transform) or 0
        spec.x = tonumber(spec.x) or 0
        spec.y = tonumber(spec.y) or 0
        spec.vrr = spec.vrr == true
        if type(spec.mirror) ~= "string" or spec.mirror == "" then
            spec.mirror = nil
        end
        draft[output.name] = spec
    end
end

local function ensureSelection()
    if selectedPort ~= nil and draft[selectedPort] ~= nil and outputByPort(selectedPort) ~= nil then
        return
    end
    selectedPort = nil
    for _, output in ipairs(outputs()) do
        if draft[output.name] and draft[output.name].enabled then
            selectedPort = output.name
            return
        end
    end
    for _, output in ipairs(outputs()) do
        if draft[output.name] then
            selectedPort = output.name
            return
        end
    end
end

local function command(argv, callback)
    local full = { HELPER }
    for _, item in ipairs(argv) do
        table.insert(full, tostring(item))
    end
    local started = noctalia.runAsync(full, function(result)
        if result.timedOut then
            callback(nil, tr("message.timeout"))
            return
        end
        local parsed = noctalia.json.decode(result.stdout or "")
        if type(parsed) == "table" and parsed.ok == true then
            callback(parsed, nil)
            return
        end
        local errorText = type(parsed) == "table" and parsed.error or result.stderr
        if type(errorText) ~= "string" or errorText == "" then
            errorText = tr("message.command_failed", { action = tostring(argv[1]) })
        end
        callback(nil, errorText)
    end, 15000)
    if not started then
        callback(nil, tr("message.cannot_start"))
    end
end

local function publishSummary()
    if type(data) ~= "table" then
        return
    end
    local summary = strings.summary(data) or {}
    summary.pending = pending ~= nil and pending.confirmed ~= true and pending.rolled_back ~= true
    local encoded = noctalia.json.encode(summary)
    if encoded ~= summaryEncoded then
        summaryEncoded = encoded
        noctalia.state.set(STATE_KEY, summary)
    end
end

local function syncPending()
    if type(data) ~= "table" then
        pending = nil
        return
    end
    pending = data.pending
    if type(pending) == "table" and pending.confirmed ~= true and pending.rolled_back ~= true then
        local deadline = tonumber(pending.deadline) or 0
        pendingRemaining = math.max(0, math.ceil(deadline - nowSeconds()))
        panel.setWantsSecondTicks(true)
    else
        pending = nil
        pendingRemaining = 0
        panel.setWantsSecondTicks(false)
    end
end

local function setMessage(text, isError)
    message = text
    messageError = isError == true
end

local function markDirty()
    dirty = true
end

local function updateSummaryAndRender()
    publishSummary()
    render()
end

refresh = function(resetDraft, keepMessage)
    sequence += 1
    local request = sequence
    busy = true
    loading = data == nil
    if not keepMessage then
        setMessage(nil, false)
    end
    render()
    command({ "status" }, function(result, errorText)
        if request ~= sequence then
            return
        end
        busy = false
        loading = false
        if errorText then
            setMessage(errorText, true)
            render()
            return
        end
        data = result
        if resetDraft or next(draft) == nil then
            syncDraftFromLive()
            dirty = false
        else
            for _, output in ipairs(outputs()) do
                if draft[output.name] == nil then
                    syncDraftFromLive()
                    dirty = false
                    break
                end
            end
        end
        ensureSelection()
        syncPending()
        publishSummary()
        render()
    end)
end

local function applyLayoutPreview()
    if busy or pending ~= nil then
        return
    end
    local layoutJson = noctalia.json.encode(draft)
    local customExists = false
    for _, profile in ipairs((type(data) == "table" and data.profiles) or {}) do
        if profile.name == "custom" then
            customExists = true
            break
        end
    end
    local argv = { "apply-layout", "--json", layoutJson, "--preview", "--timeout", tostring(PREVIEW_SECONDS),
        "--commit-profile", "custom" }
    if customExists then
        table.insert(argv, "--update-profile")
    else
        table.insert(argv, "--save-current")
    end
    busy = true
    setMessage(nil, false)
    render()
    command(argv, function(result, errorText)
        busy = false
        if errorText then
            setMessage(errorText, true)
            render()
            return
        end
        setMessage(tr("message.preview_applied"), false)
        refresh(true, true)
    end)
end

local function applyProfilePreview(name, label)
    if busy or pending ~= nil then
        return
    end
    busy = true
    setMessage(nil, false)
    render()
    command({ "apply", name, "--preview", "--timeout", tostring(PREVIEW_SECONDS) }, function(result, errorText)
        busy = false
        if errorText then
            setMessage(errorText, true)
            render()
            return
        end
        setMessage(tr("message.preview_profile", { label = label or name }), false)
        refresh(true, true)
    end)
end

local function confirmPreview()
    if busy or pending == nil then
        return
    end
    local token = pending.token
    busy = true
    setMessage(nil, false)
    render()
    command({ "confirm", token }, function(result, errorText)
        busy = false
        if errorText then
            setMessage(errorText, true)
            render()
            return
        end
        setMessage(tr("message.confirmed"), false)
        refresh(true, true)
    end)
end

local function cancelPreview()
    if busy or pending == nil then
        return
    end
    local token = pending.token
    busy = true
    setMessage(nil, false)
    render()
    command({ "cancel", token }, function(result, errorText)
        busy = false
        if errorText then
            setMessage(errorText, true)
            render()
            return
        end
        setMessage(tr("message.reverted"), false)
        refresh(true, true)
    end)
end

local function deleteProfile(name)
    if busy or pending ~= nil then
        return
    end
    busy = true
    setMessage(nil, false)
    render()
    command({ "delete", name }, function(result, errorText)
        busy = false
        deleteConfirm = nil
        if errorText then
            setMessage(errorText, true)
            render()
            return
        end
        setMessage(tr("message.deleted", { name = name }), false)
        refresh(true, true)
    end)
end

local function submitSaveProfile()
    if busy or pending ~= nil then
        return
    end
    local name = noctalia.string.trim(saveName or "")
    local label = noctalia.string.trim(saveLabel or "")
    if name == "" then
        setMessage(tr("message.name_required"), true)
        render()
        return
    end
    if name:match("^[%w%._%-]+$") == nil or #name > 40 then
        setMessage(tr("message.name_invalid"), true)
        render()
        return
    end
    for _, profile in ipairs((type(data) == "table" and data.profiles) or {}) do
        if profile.name == name and profile.builtin then
            setMessage(tr("message.builtin_reserved"), true)
            render()
            return
        end
    end
    local argv = { "save", name }
    if label ~= "" then
        table.insert(argv, "--label")
        table.insert(argv, label)
    end
    busy = true
    setMessage(nil, false)
    render()
    command(argv, function(result, errorText)
        busy = false
        if errorText then
            setMessage(errorText, true)
            render()
            return
        end
        saveName, saveLabel = "", ""
        saveEpoch += 1
        setMessage(tr("message.saved", { name = name }), false)
        refresh(true, true)
    end)
end

-- ── Draft interactions ──────────────────────────────────────────────────────

local function referencePortFor(port)
    local bestPort, bestArea = nil, -1
    for _, output in ipairs(outputs()) do
        if output.name ~= port then
            local spec = draft[output.name]
            if spec and spec.enabled and not spec.mirror then
                local width, height = logicalSize(output, spec)
                local area = width * height
                if output.focused then
                    return output.name
                end
                if area > bestArea then
                    bestPort = output.name
                    bestArea = area
                end
            end
        end
    end
    return bestPort
end

local function placeRelative(port, direction)
    if busy or pending ~= nil then
        return
    end
    local spec = draft[port]
    local output = outputByPort(port)
    if spec == nil or output == nil then
        return
    end
    if not spec.enabled then
        setMessage(tr("message.enable_first", { name = output.name }), true)
        render()
        return
    end
    local reference = referencePortFor(port)
    if reference == nil then
        setMessage(tr("message.need_second"), true)
        render()
        return
    end
    local refSpec = draft[reference]
    local refOutput = outputByPort(reference)
    local width, height = logicalSize(output, spec)
    local refWidth, refHeight = logicalSize(refOutput, refSpec)
    local refX = tonumber(refSpec.x) or 0
    local refY = tonumber(refSpec.y) or 0
    local x, y
    if direction == "left" then
        x = refX - width
        y = refY + math.floor((refHeight - height) / 2 + 0.5)
    elseif direction == "right" then
        x = refX + refWidth
        y = refY + math.floor((refHeight - height) / 2 + 0.5)
    elseif direction == "above" then
        x = refX + math.floor((refWidth - width) / 2 + 0.5)
        y = refY - height
    else
        x = refX + math.floor((refWidth - width) / 2 + 0.5)
        y = refY + refHeight
    end
    spec.x = math.floor(x + 0.5)
    spec.y = math.floor(y + 0.5)
    spec.mirror = nil
    selectedPort = port
    markDirty()
    setMessage(nil, false)
    render()
end

function onDisplaysDrop(payload, value)
    if type(payload) ~= "string" or draft[payload] == nil then
        return
    end
    if value == "left" or value == "right" or value == "above" or value == "below" then
        placeRelative(payload, value)
    end
end

local function nudge(port, dx, dy)
    if busy or pending ~= nil then
        return
    end
    local spec = draft[port]
    if spec == nil then
        return
    end
    spec.x = (tonumber(spec.x) or 0) + dx
    spec.y = (tonumber(spec.y) or 0) + dy
    markDirty()
    setMessage(nil, false)
    render()
end

local function centerPort(port)
    if busy or pending ~= nil then
        return
    end
    local spec = draft[port]
    if spec == nil then
        return
    end
    spec.x, spec.y = 0, 0
    markDirty()
    setMessage(nil, false)
    render()
end

local function resolutionsFor(output, spec)
    local seen, list = {}, {}
    for _, mode in ipairs(type(output.available_modes) == "table" and output.available_modes or {}) do
        local key = tostring(mode.width) .. "x" .. tostring(mode.height)
        if not seen[key] then
            seen[key] = true
            table.insert(list, { width = mode.width, height = mode.height })
        end
    end
    if #list == 0 then
        local width, height = modeDims(output, spec)
        table.insert(list, { width = width, height = height })
    end
    table.sort(list, function(a, b)
        if a.width * a.height ~= b.width * b.height then
            return a.width * a.height > b.width * b.height
        end
        return a.width > b.width
    end)
    return list
end

local function refreshRatesFor(output, width, height, fallback)
    local list = {}
    for _, mode in ipairs(type(output.available_modes) == "table" and output.available_modes or {}) do
        if mode.width == width and mode.height == height then
            table.insert(list, mode)
        end
    end
    if #list == 0 then
        table.insert(list, { width = width, height = height, refresh = fallback or 60 })
    end
    table.sort(list, function(a, b)
        return (a.refresh or 0) > (b.refresh or 0)
    end)
    return list
end

-- ── Visual layout map ───────────────────────────────────────────────────────

local function buildMap(specs, width, height, interactive, hideLabels)
    local boxes = {}
    local mirroredTargets = {}
    for _, output in ipairs(outputs()) do
        local spec = specs[output.name]
        if spec and spec.enabled and spec.mirror ~= nil then
            mirroredTargets[spec.mirror] = (mirroredTargets[spec.mirror] or 0) + 1
        end
    end
    for _, output in ipairs(outputs()) do
        local spec = specs[output.name]
        if spec and spec.enabled and spec.mirror == nil then
            local boxWidth, boxHeight = logicalSize(output, spec)
            table.insert(boxes, {
                name = output.name,
                x = tonumber(spec.x) or 0,
                y = tonumber(spec.y) or 0,
                w = boxWidth,
                h = boxHeight,
            })
        end
    end
    if #boxes == 0 then
        return ui.column({
            width = width,
            height = height,
            align = "center",
            justify = "center",
            fill = "surface_container/0.16",
            border = "outline_variant/0.35",
            borderWidth = 1,
            radius = 10,
        }, {
            ui.label({
                text = interactive and tr("layout.empty") or tr("layout.empty_thumb"),
                fontSize = interactive and 11 or 8,
                color = "on_surface_variant",
            }),
        })
    end

    local minX, minY, maxX, maxY = math.huge, math.huge, -math.huge, -math.huge
    for _, box in ipairs(boxes) do
        minX = math.min(minX, box.x)
        minY = math.min(minY, box.y)
        maxX = math.max(maxX, box.x + box.w)
        maxY = math.max(maxY, box.y + box.h)
    end
    local compact = hideLabels == true
    local pad = interactive and 8 or (compact and 2 or 5)
    local totalW = math.max(1, maxX - minX)
    local totalH = math.max(1, maxY - minY)
    local scale = math.min(math.max(1, width - 2 * pad) / totalW, math.max(1, height - 2 * pad) / totalH)

    local minTileW = interactive and 46 or (compact and 6 or 20)
    local minTileH = interactive and 24 or (compact and 4 or 12)
    local items = {}
    for _, box in ipairs(boxes) do
        local itemW = math.max(minTileW, box.w * scale)
        local itemH = math.max(minTileH, box.h * scale)
        table.insert(items, {
            name = box.name,
            x = (box.x - minX) * scale,
            y = (box.y - minY) * scale,
            w = itemW,
            h = itemH,
            mirrored = mirroredTargets[box.name] or 0,
        })
    end
    table.sort(items, function(a, b)
        if math.abs(a.y - b.y) > 2 then
            return a.y < b.y
        end
        return a.x < b.x
    end)

    local rows = {}
    for _, item in ipairs(items) do
        local placed = false
        for _, row in ipairs(rows) do
            if item.y < row.bottom - 1 and row.top < item.y + item.h - 1 then
                table.insert(row.items, item)
                row.top = math.min(row.top, item.y)
                row.bottom = math.max(row.bottom, item.y + item.h)
                placed = true
                break
            end
        end
        if not placed then
            table.insert(rows, { top = item.y, bottom = item.y + item.h, items = { item } })
        end
    end
    table.sort(rows, function(a, b) return a.top < b.top end)
    for _, row in ipairs(rows) do
        table.sort(row.items, function(a, b) return a.x < b.x end)
    end

    local rowNodes = {}
    local previousBottom = 0
    for rowIndex, row in ipairs(rows) do
        if rowIndex > 1 then
            local gap = row.top - previousBottom
            if gap > 1 then
                table.insert(rowNodes, ui.spacer({ height = math.floor(gap + 0.5) }))
            end
        end
        local cols = {}
        local cursorX = 0
        for _, item in ipairs(row.items) do
            local offset = item.x - cursorX
            if offset > 1 then
                table.insert(cols, ui.spacer({ width = math.floor(offset + 0.5) }))
            end
            local cell = {}
            local topPad = item.y - row.top
            if topPad > 1 then
                table.insert(cell, ui.spacer({ height = math.floor(topPad + 0.5) }))
            end
            local isSelected = interactive and item.name == selectedPort
            local labelText = item.name
            if item.mirrored > 0 then
                labelText = labelText .. " +" .. tostring(item.mirrored)
            end
            local tile
            if interactive then
                local output = outputByPort(item.name)
                local modeWidth, modeHeight = modeDims(output, specs[item.name])
                local tileChildren = {
                    ui.label({
                        text = labelText,
                        fontSize = 9,
                        fontWeight = "bold",
                        color = "on_surface",
                        maxLines = 1,
                    }),
                }
                if item.h >= 32 then
                    table.insert(tileChildren, ui.label({
                        text = string.format("%d×%d", modeWidth, modeHeight),
                        fontSize = 7,
                        color = "on_surface_variant",
                        maxLines = 1,
                    }))
                end
                tile = ui.column({
                    key = "map-" .. item.name,
                    width = math.floor(item.w + 0.5),
                    height = math.floor(item.h + 0.5),
                    fill = isSelected and "primary/0.10" or "surface_container_high/0.55",
                    border = isSelected and "primary/0.50" or "outline_variant/0.40",
                    borderWidth = 1,
                    radius = 6,
                    align = "center",
                    justify = "center",
                    paddingH = 3,
                    onClick = function()
                        if selectedPort ~= item.name then
                            selectedPort = item.name
                            deleteConfirm = nil
                            render()
                        end
                    end,
                }, tileChildren)
            else
                local shortName = item.name:match("^[^-]+") or item.name
                local tileChildren = {}
                if hideLabels ~= true then
                    table.insert(tileChildren, ui.label({
                        text = shortName,
                        fontSize = 7,
                        fontWeight = "bold",
                        color = "on_surface",
                        maxLines = 1,
                    }))
                end
                tile = ui.column({
                    width = math.floor(item.w + 0.5),
                    height = math.floor(item.h + 0.5),
                    fill = compact and "on_surface_variant/0.42" or (item.name == selectedPort and "primary/0.10" or "surface_container_high/0.50"),
                    border = compact and "on_surface/0.16" or "outline_variant/0.30",
                    borderWidth = 1,
                    radius = compact and 2 or 4,
                    align = "center",
                    justify = "center",
                    paddingH = compact and 0 or 1,
                }, tileChildren)
            end
            table.insert(cell, tile)
            table.insert(cols, ui.column({ gap = 0, align = "start" }, cell))
            cursorX = item.x + item.w
        end
        table.insert(rowNodes, ui.row({ gap = 0, align = "start" }, cols))
        previousBottom = row.bottom
    end

    return ui.column({
        width = width,
        height = height,
        align = "center",
        justify = "center",
        fill = compact and "surface_container_high/0.25" or "surface_container/0.10",
        border = "outline_variant/0.28",
        borderWidth = 1,
        radius = compact and 5 or 10,
    }, {
        ui.column({ gap = 0, align = "center" }, rowNodes),
    })
end

-- ── Panel sections ──────────────────────────────────────────────────────────

local function badge(text, color)
    return ui.row({
        fill = (color or "on_surface_variant") .. "/0.10",
        radius = 999,
        paddingH = 6,
        paddingV = 1,
        align = "center",
    }, {
        ui.label({
            text = text,
            fontSize = 9,
            color = color or "on_surface_variant",
        }),
    })
end

local function heading(text, subtitle)
    local children = { ui.label({ text = text, fontSize = 12, fontWeight = "bold", color = "on_surface" }) }
    if type(subtitle) == "string" and subtitle ~= "" then
        table.insert(children, ui.label({ text = subtitle, fontSize = 10, color = "on_surface_variant", maxLines = 2 }))
    end
    return ui.column({ gap = 1, flexGrow = 1 }, children)
end

local function field(label, control)
    return ui.column({ gap = 3, flexGrow = 1, align = "stretch" }, {
        ui.label({ text = label, fontSize = 9, color = "on_surface_variant" }),
        control,
    })
end

local function sectionBox(children, gapValue, paddingValue)
    return ui.column({
        gap = gapValue or 7,
        align = "stretch",
        fill = "surface_container/0.12",
        border = "outline_variant/0.25",
        borderWidth = 1,
        radius = 10,
        padding = paddingValue or 8,
    }, children)
end

local function headerBar()
    local activeLabel = type(data) == "table" and strings.active_profile(data) or tr("profile.custom")
    local statusText = tr("status.loading")
    if type(data) == "table" then
        statusText = tr("panel.status_connected", {
            connected = tostring(#outputs()),
            enabled = tostring(enabledCount()),
        })
    end
    return ui.row({ gap = 6, align = "center" }, {
        ui.glyph({ name = "device-desktop", size = 15, color = "on_surface_variant" }),
        ui.label({ text = tr("panel.title"), fontSize = 14, fontWeight = "bold", color = "on_surface" }),
        ui.label({ text = statusText, fontSize = 9, color = "on_surface_variant", flexGrow = 1, maxLines = 1 }),
        ui.row({
            fill = "surface_container_high/0.45",
            radius = 999,
            paddingH = 7,
            paddingV = 2,
            align = "center",
        }, {
            ui.label({ text = activeLabel, fontSize = 9, color = "on_surface_variant", maxLines = 1 }),
        }),
        ui.button({
            glyph = "refresh",
            variant = "ghost",
            controlSize = "sm",
            tooltip = tr("action.refresh_tip"),
            enabled = not busy,
            onClick = function()
                refresh(false, false)
            end,
        }),
        ui.button({
            glyph = "x",
            variant = "ghost",
            controlSize = "sm",
            tooltip = tr("action.close_tip"),
            onClick = function()
                panel.close()
            end,
        }),
    })
end

local function tabs()
    local function tabButton(id, label, glyph)
        return ui.row({
            key = "tab-" .. id,
            gap = 4,
            align = "center",
            paddingH = 8,
            paddingV = 3,
            radius = 7,
            fill = page == id and "surface_container_high/0.55" or "surface_container/0.0",
            onClick = function()
                if page ~= id then
                    page = id
                    deleteConfirm = nil
                    render()
                end
            end,
        }, {
            ui.glyph({ name = glyph, size = 12, color = page == id and "on_surface" or "on_surface_variant" }),
            ui.label({
                text = label,
                fontSize = 11,
                fontWeight = page == id and "bold" or "normal",
                color = page == id and "on_surface" or "on_surface_variant",
            }),
        })
    end
    return ui.row({
        gap = 2,
        align = "center",
        fill = "surface_container/0.10",
        radius = 8,
        padding = 2,
    }, {
        tabButton("displays", tr("tab.displays"), "layout-grid"),
        tabButton("profiles", tr("tab.profiles"), "stack-2"),
    })
end

local function messageLine()
    if busy and data ~= nil then
        return ui.row({ gap = 6, align = "center" }, {
            ui.glyph({ name = "refresh", size = 12, color = "on_surface_variant" }),
            ui.label({ text = tr("status.updating"), fontSize = 10, color = "on_surface_variant" }),
        })
    end
    if message == nil then
        return nil
    end
    return ui.row({
        gap = 6,
        align = "start",
        fill = (messageError and "error" or "surface_container_high") .. "/0.10",
        radius = 8,
        paddingH = 8,
        paddingV = 4,
    }, {
        ui.glyph({ name = messageError and "alert-triangle" or "info-circle", size = 12, color = messageError and "error" or "on_surface_variant" }),
        ui.label({ text = message, fontSize = 9, color = messageError and "error" or "on_surface", flexGrow = 1, maxLines = 3 }),
    })
end

local function pendingBanner()
    if type(pending) ~= "table" or pending.confirmed == true or pending.rolled_back == true then
        return nil
    end
    local timeout = math.max(1, tonumber(pending.timeout) or PREVIEW_SECONDS)
    local remaining = math.max(0, math.ceil((tonumber(pending.deadline) or 0) - nowSeconds()))
    pendingRemaining = remaining
    local progress = math.max(0, math.min(1, remaining / timeout))
    return ui.column({
        gap = 4,
        align = "stretch",
        fill = "surface_container/0.16",
        border = "primary/0.28",
        borderWidth = 1,
        radius = 9,
        padding = 8,
    }, {
        ui.row({ gap = 6, align = "center" }, {
            ui.glyph({ name = "clock", size = 13, color = "primary" }),
            ui.label({
                text = tr("pending.title", { seconds = tostring(remaining) }),
                fontSize = 10,
                fontWeight = "bold",
                color = "on_surface",
                flexGrow = 1,
                maxLines = 1,
            }),
            ui.button({
                text = tr("action.revert"),
                variant = "ghost",
                controlSize = "sm",
                enabled = not busy,
                onClick = function() cancelPreview() end,
            }),
            ui.button({
                text = tr("action.keep"),
                variant = "secondary",
                controlSize = "sm",
                enabled = not busy,
                onClick = function() confirmPreview() end,
            }),
        }),
        ui.progress({
            progress = progress,
            fill = "primary/0.80",
            track = "outline_variant/0.35",
            radius = 3,
            height = 2,
        }),
        ui.label({
            text = tr("pending.note"),
            fontSize = 8,
            color = "on_surface_variant",
            maxLines = 2,
        }),
    })
end

local function dropZone(value, glyphName, width, height)
    return ui.dropZone({
        key = "dz-" .. value,
        accepts = { DRAG_TYPE },
        value = value,
        onDrop = "onDisplaysDrop",
        width = width,
        height = height,
        radius = 6,
        fill = "surface_container/0.08",
        border = "outline_variant/0.25",
        borderWidth = 1,
        align = "center",
        justify = "center",
        expandOnDrag = true,
        hitSlop = 10,
    }, {
        ui.glyph({ name = glyphName, size = 11, color = "on_surface_variant" }),
    })
end

local function layoutSection()
    local mapWidth, mapHeight = 158, 104
    local map = buildMap(draft, mapWidth, mapHeight, true)
    local arrangement
    if enabledCount() >= 2 then
        arrangement = ui.column({ gap = 3, align = "center" }, {
            dropZone("above", "chevron-up", mapWidth, 14),
            ui.row({ gap = 3, align = "center", justify = "center" }, {
                dropZone("left", "chevron-left", 16, mapHeight),
                map,
                dropZone("right", "chevron-right", 16, mapHeight),
            }),
            dropZone("below", "chevron-down", mapWidth, 14),
        })
    else
        arrangement = ui.row({ gap = 0, align = "center", justify = "center" }, { map })
    end

    local mirrorRows = {}
    for _, output in ipairs(outputs()) do
        local spec = draft[output.name]
        if spec and spec.enabled and spec.mirror ~= nil then
            table.insert(mirrorRows, tr("layout.mirror_item", { name = output.name, target = spec.mirror }))
        end
    end

    local monitorRows = {}
    for _, output in ipairs(outputs()) do
        local spec = draft[output.name]
        if spec ~= nil then
            local isSelected = output.name == selectedPort
            local statusText
            if not spec.enabled then
                statusText = tr("monitor.off")
            else
                local width, height = modeDims(output, spec)
                statusText = string.format("%d×%d · %s", width, height, formatScale(spec.scale or output.scale or 1))
                if spec.mirror ~= nil then
                    statusText = statusText .. tr("monitor.mirror_suffix")
                end
            end
            table.insert(monitorRows, ui.row({
                key = "monitor-row-" .. output.name,
                gap = 4,
                align = "center",
                fill = isSelected and "primary/0.07" or "surface_container/0.08",
                border = isSelected and "primary/0.28" or "outline_variant/0.18",
                borderWidth = 1,
                radius = 7,
                paddingH = 4,
                paddingV = 3,
                onClick = function()
                    if selectedPort ~= output.name then
                        selectedPort = output.name
                        deleteConfirm = nil
                        render()
                    end
                end,
            }, {
                ui.dragSource({
                    key = "grip-" .. output.name,
                    dragType = DRAG_TYPE,
                    payload = output.name,
                    previewAncestor = 1,
                    liftFromLayout = true,
                    width = 18,
                    height = 18,
                    align = "center",
                    justify = "center",
                    tooltip = tr("layout.drag_tip"),
                }, {
                    ui.glyph({ name = "grip-vertical", size = 11, color = "on_surface_variant" }),
                }),
                ui.column({ gap = 0, flexGrow = 1, align = "start" }, {
                    ui.label({
                        text = output.name,
                        fontSize = 10,
                        fontWeight = "bold",
                        color = "on_surface",
                        maxLines = 1,
                    }),
                    ui.label({
                        text = statusText,
                        fontSize = 8,
                        color = "on_surface_variant",
                        maxLines = 1,
                    }),
                }),
            }))
        end
    end

    local selectedSpec = selectedPort and draft[selectedPort] or nil
    local canArrange = selectedSpec ~= nil and selectedSpec.enabled and selectedSpec.mirror == nil
        and referencePortFor(selectedPort) ~= nil and not busy and pending == nil
    local directionRow = ui.row({ gap = 2, align = "center" }, {
        ui.label({
            text = selectedPort and tr("layout.move", { name = selectedPort }) or tr("layout.select_display"),
            fontSize = 8,
            color = "on_surface_variant",
            flexGrow = 1,
            maxLines = 1,
        }),
        ui.button({ glyph = "chevron-up", variant = "ghost", controlSize = "sm", enabled = canArrange, tooltip = tr("layout.tip_above"), onClick = function() placeRelative(selectedPort, "above") end }),
        ui.button({ glyph = "chevron-left", variant = "ghost", controlSize = "sm", enabled = canArrange, tooltip = tr("layout.tip_left"), onClick = function() placeRelative(selectedPort, "left") end }),
        ui.button({ glyph = "chevron-right", variant = "ghost", controlSize = "sm", enabled = canArrange, tooltip = tr("layout.tip_right"), onClick = function() placeRelative(selectedPort, "right") end }),
        ui.button({ glyph = "chevron-down", variant = "ghost", controlSize = "sm", enabled = canArrange, tooltip = tr("layout.tip_below"), onClick = function() placeRelative(selectedPort, "below") end }),
    })

    local children = {
        ui.row({ gap = 4, align = "center" }, {
            ui.label({ text = tr("layout.title"), fontSize = 11, fontWeight = "bold", color = "on_surface" }),
            ui.label({ text = tr("layout.compact_hint"), fontSize = 8, color = "on_surface_variant", flexGrow = 1, maxLines = 1 }),
        }),
        arrangement,
        ui.column({ gap = 3, align = "stretch" }, monitorRows),
        directionRow,
    }
    if #mirrorRows > 0 then
        table.insert(children, ui.label({
            text = tr("layout.mirror_line", { rows = table.concat(mirrorRows, " · ") }),
            fontSize = 8,
            color = "on_surface_variant",
            maxLines = 2,
        }))
    end
    return ui.column({ gap = 5, align = "stretch" }, children)
end

local function quickProfiles()
    local profiles = type(data) == "table" and type(data.profiles) == "table" and data.profiles or {}
    local cells = {}
    for index, profile in ipairs(profiles) do
        if index > 6 then
            break
        end
        local active = profile.active == true
        local available = profile.available ~= false
        local label = strings.profile_label(profile.name, profile.label)
        table.insert(cells, ui.row({
            key = "quick-profile-" .. profile.name,
            flexGrow = 1,
            gap = 4,
            align = "center",
            fill = active and "primary/0.06" or "surface_container/0.08",
            border = active and "primary/0.28" or "outline_variant/0.16",
            borderWidth = 1,
            radius = 7,
            paddingH = 4,
            paddingV = 3,
            opacity = available and 1 or 0.55,
            onClick = function()
                if available and not busy and pending == nil then
                    applyProfilePreview(profile.name, label)
                end
            end,
        }, {
            buildMap(profile.layout or {}, 30, 20, false, true),
            ui.label({
                text = label,
                fontSize = 9,
                color = active and "on_surface" or "on_surface_variant",
                flexGrow = 1,
                maxLines = 1,
            }),
        }))
    end
    local rows = {}
    for index = 1, #cells, 2 do
        local pair = { cells[index] }
        if cells[index + 1] ~= nil then
            table.insert(pair, cells[index + 1])
        end
        table.insert(rows, ui.row({ gap = 5, align = "stretch" }, pair))
    end
    return ui.column({ gap = 4, align = "stretch" }, {
        ui.row({ gap = 4, align = "center" }, {
            ui.label({ text = tr("profiles.title"), fontSize = 10, fontWeight = "bold", color = "on_surface_variant", flexGrow = 1 }),
            ui.button({
                glyph = "adjustments-horizontal",
                variant = "ghost",
                controlSize = "sm",
                tooltip = tr("profiles.title"),
                onClick = function()
                    page = "profiles"
                    deleteConfirm = nil
                    render()
                end,
            }),
        }),
        ui.column({ gap = 5, align = "stretch" }, rows),
    })
end

local function selectedMonitorEditor()
    local port = selectedPort
    local output = port and outputByPort(port) or nil
    local spec = port and draft[port] or nil
    if output == nil or spec == nil then
        return nil
    end

    local resolutions = resolutionsFor(output, spec)
    local resolutionLabels = {}
    local modeWidth, modeHeight, modeRefresh = modeDims(output, spec)
    local resolutionIndex = 0
    for index, item in ipairs(resolutions) do
        table.insert(resolutionLabels, string.format("%d×%d", item.width, item.height))
        if item.width == modeWidth and item.height == modeHeight then
            resolutionIndex = index - 1
        end
    end

    local rates = refreshRatesFor(output, modeWidth, modeHeight, modeRefresh)
    local rateLabels = {}
    local rateIndex = 0
    for index, item in ipairs(rates) do
        table.insert(rateLabels, formatHz(item.refresh or 0))
        if math.abs((item.refresh or 0) - (modeRefresh or 0)) <= 0.3 then
            rateIndex = index - 1
        end
    end

    local mirrorLabels = { tr("monitor.not_mirrored") }
    local mirrorTargets = {}
    for _, other in ipairs(outputs()) do
        if other.name ~= port then
            table.insert(mirrorTargets, other.name)
            table.insert(mirrorLabels, other.name)
        end
    end
    local mirrorIndex = 0
    if spec.mirror ~= nil then
        for index, name in ipairs(mirrorTargets) do
            if name == spec.mirror then
                mirrorIndex = index
                break
            end
        end
    end

    local transform = tonumber(spec.transform) or 0
    local rotationLabels = {}
    for index, item in ipairs(ROTATIONS) do
        rotationLabels[index] = tr(item.key)
    end

    local detail = output.label or output.description or ""
    local monitorKind = output.is_internal and tr("monitor.builtin") or tr("monitor.external")
    if detail ~= "" then
        monitorKind = monitorKind .. " · " .. detail
    end
    local enableRow = ui.row({ gap = 6, align = "center", flexGrow = 1 }, {
        ui.column({ gap = 0, flexGrow = 1, align = "start" }, {
            ui.label({ text = output.name, fontSize = 12, fontWeight = "bold", color = "on_surface", maxLines = 1 }),
            ui.label({
                text = monitorKind,
                fontSize = 8,
                color = "on_surface_variant",
                maxLines = 1,
            }),
        }),
        ui.label({ text = tr("monitor.enabled"), fontSize = 9, color = "on_surface_variant" }),
        ui.toggle({
            key = "toggle-enabled-" .. port,
            checked = spec.enabled == true,
            enabled = not busy and pending == nil,
            onChange = function(value)
                local nextValue = value == "true"
                if not nextValue and spec.enabled and enabledCount() <= 1 then
                    setMessage(tr("message.keep_one"), true)
                    render()
                    return
                end
                spec.enabled = nextValue
                if not nextValue then
                    spec.mirror = nil
                end
                markDirty()
                setMessage(nil, false)
                render()
            end,
        }),
    })

    local resolutionSelect = ui.select({
        key = "resolution-" .. port,
        options = resolutionLabels,
        selectedIndex = resolutionIndex,
        controlSize = "sm",
        enabled = not busy and pending == nil and #resolutionLabels > 0,
        onChange = function(index)
            local selected = tonumber(index)
            if selected == nil then
                return
            end
            local choice = resolutions[selected + 1]
            if choice == nil then
                return
            end
            local choices = refreshRatesFor(output, choice.width, choice.height, modeRefresh)
            local nextRefresh = choices[1] and choices[1].refresh or 60
            for _, item in ipairs(choices) do
                if math.abs((item.refresh or 0) - (modeRefresh or 0)) <= 0.3 then
                    nextRefresh = item.refresh
                    break
                end
            end
            spec.mode = formatMode(choice.width, choice.height, nextRefresh)
            markDirty()
            setMessage(nil, false)
            render()
        end,
    })

    local refreshSelect = ui.select({
        key = "refresh-" .. port,
        options = rateLabels,
        selectedIndex = rateIndex,
        controlSize = "sm",
        enabled = not busy and pending == nil and #rateLabels > 0,
        onChange = function(index)
            local selected = tonumber(index)
            if selected == nil then
                return
            end
            local choice = rates[selected + 1]
            if choice == nil then
                return
            end
            spec.mode = formatMode(modeWidth, modeHeight, choice.refresh or modeRefresh or 60)
            markDirty()
            setMessage(nil, false)
            render()
        end,
    })

    local rotationSelect = ui.select({
        key = "rotation-" .. port,
        options = rotationLabels,
        selectedIndex = math.max(0, math.min(#rotationLabels - 1, transform)),
        controlSize = "sm",
        enabled = not busy and pending == nil,
        onChange = function(index)
            local selected = tonumber(index)
            if selected == nil then
                return
            end
            spec.transform = selected
            markDirty()
            setMessage(nil, false)
            render()
        end,
    })

    local scaleSlider = ui.column({ gap = 4, align = "stretch", flexGrow = 1 }, {
        ui.row({ gap = 6, align = "center", justify = "space_between" }, {
            ui.label({ text = tr("field.scale"), fontSize = 10, color = "on_surface_variant" }),
            ui.label({ text = formatScale(spec.scale or 1), fontSize = 10, fontWeight = "bold", color = "on_surface" }),
        }),
        ui.slider({
            key = "scale-" .. port,
            min = 0.5,
            max = 4.0,
            step = 0.05,
            value = tonumber(spec.scale) or 1,
            controlSize = "sm",
            enabled = not busy and pending == nil,
            onChange = function(value)
                local nextValue = tonumber(value)
                if nextValue == nil then
                    return
                end
                if math.abs(nextValue - (tonumber(spec.scale) or 1)) < 0.001 then
                    return
                end
                spec.scale = nextValue
                markDirty()
                setMessage(nil, false)
                render()
            end,
        }),
    })

    local vrrToggle = ui.row({ gap = 8, align = "center", justify = "space_between" }, {
        ui.label({ text = tr("field.vrr"), fontSize = 10, color = "on_surface_variant" }),
        ui.toggle({
            key = "vrr-" .. port,
            checked = spec.vrr == true,
            enabled = not busy and pending == nil,
            onChange = function(value)
                spec.vrr = value == "true"
                markDirty()
                setMessage(nil, false)
                render()
            end,
        }),
    })

    local mirrorSelect = ui.select({
        key = "mirror-" .. port,
        options = mirrorLabels,
        selectedIndex = mirrorIndex,
        controlSize = "sm",
        enabled = not busy and pending == nil and #mirrorTargets > 0,
        onChange = function(index)
            local selected = tonumber(index)
            if selected == nil then
                return
            end
            if selected == 0 then
                spec.mirror = nil
            else
                spec.mirror = mirrorTargets[selected]
            end
            markDirty()
            setMessage(nil, false)
            render()
        end,
    })

    local xValue = tonumber(spec.x) or 0
    local yValue = tonumber(spec.y) or 0
    local positionRow = ui.column({ gap = 2, align = "stretch" }, {
        ui.row({ gap = 3, align = "center" }, {
            ui.label({ text = "X", fontSize = 9, color = "on_surface_variant", width = 10 }),
            ui.button({ glyph = "minus", variant = "ghost", controlSize = "sm", enabled = not busy and pending == nil, tooltip = tr("pos.left"), onClick = function() nudge(port, -16, 0) end }),
            ui.label({ text = tostring(xValue), fontSize = 9, fontWeight = "bold", color = "on_surface", flexGrow = 1, textAlign = "center" }),
            ui.button({ glyph = "plus", variant = "ghost", controlSize = "sm", enabled = not busy and pending == nil, tooltip = tr("pos.right"), onClick = function() nudge(port, 16, 0) end }),
        }),
        ui.row({ gap = 3, align = "center" }, {
            ui.label({ text = "Y", fontSize = 9, color = "on_surface_variant", width = 10 }),
            ui.button({ glyph = "minus", variant = "ghost", controlSize = "sm", enabled = not busy and pending == nil, tooltip = tr("pos.up"), onClick = function() nudge(port, 0, -16) end }),
            ui.label({ text = tostring(yValue), fontSize = 9, fontWeight = "bold", color = "on_surface", flexGrow = 1, textAlign = "center" }),
            ui.button({ glyph = "plus", variant = "ghost", controlSize = "sm", enabled = not busy and pending == nil, tooltip = tr("pos.down"), onClick = function() nudge(port, 0, 16) end }),
            ui.button({ text = "0,0", controlSize = "sm", variant = "ghost", enabled = not busy and pending == nil, tooltip = tr("pos.center"), onClick = function() centerPort(port) end }),
        }),
    })

    local children = {
        ui.row({ gap = 6, align = "center" }, {
            ui.glyph({ name = "device-desktop", size = 14, color = "on_surface_variant" }),
            enableRow,
        }),
        ui.separator({ spacing = 1, color = "outline_variant/0.22" }),
        ui.row({ gap = 6, align = "start" }, {
            field(tr("field.resolution"), resolutionSelect),
        }),
        ui.row({ gap = 6, align = "start" }, {
            field(tr("field.refresh"), refreshSelect),
        }),
        ui.row({ gap = 6, align = "start" }, {
            field(tr("field.rotation"), rotationSelect),
        }),
        scaleSlider,
    }
    table.insert(children, ui.row({
        key = "advanced-" .. port,
        gap = 4,
        align = "center",
        paddingV = 2,
        onClick = function()
            advancedOpen = not advancedOpen
            render()
        end,
    }, {
        ui.glyph({ name = advancedOpen and "chevron-up" or "chevron-down", size = 11, color = "on_surface_variant" }),
        ui.label({ text = tr(advancedOpen and "action.less" or "action.more"), fontSize = 9, color = "on_surface_variant", flexGrow = 1, maxLines = 1 }),
    }))
    if advancedOpen then
        table.insert(children, field(tr("monitor.mirror_to"), mirrorSelect))
        table.insert(children, vrrToggle)
        table.insert(children, ui.separator({ spacing = 1, color = "outline_variant/0.22" }))
        table.insert(children, ui.label({ text = tr("field.position"), fontSize = 9, color = "on_surface_variant" }))
        table.insert(children, positionRow)
    end

    return ui.column({
        gap = 7,
        align = "stretch",
        flexGrow = 1,
        fill = "surface_container/0.12",
        border = "outline_variant/0.25",
        borderWidth = 1,
        radius = 10,
        padding = 8,
    }, children)
end

local function displayPage()
    local left = ui.column({ width = 200, gap = 8, align = "stretch" }, {
        layoutSection(),
        quickProfiles(),
    })
    local editor = selectedMonitorEditor()
    local right = editor or ui.column({
        flexGrow = 1,
        padding = 16,
        align = "center",
        justify = "center",
        fill = "surface_container/0.08",
        border = "outline_variant/0.22",
        borderWidth = 1,
        radius = 10,
    }, {
        ui.label({ text = tr("layout.select_display"), fontSize = 10, color = "on_surface_variant" }),
    })
    return {
        ui.row({ gap = 10, align = "start", flexGrow = 1 }, { left, right }),
    }
end

local function profileCard(profile)
    local active = profile.active == true
    local available = profile.available ~= false
    local actions = {}
    if deleteConfirm == profile.name then
        table.insert(actions, ui.label({ text = tr("profiles.delete_confirm"), fontSize = 10, color = "error", maxLines = 2 }))
        table.insert(actions, ui.button({
            text = tr("action.delete"),
            variant = "destructive",
            controlSize = "sm",
            enabled = not busy and pending == nil,
            onClick = function() deleteProfile(profile.name) end,
        }))
        table.insert(actions, ui.button({
            text = tr("action.cancel"),
            variant = "ghost",
            controlSize = "sm",
            onClick = function()
                deleteConfirm = nil
                render()
            end,
        }))
    else
        local displayLabel = strings.profile_label(profile.name, profile.label)
        table.insert(actions, ui.button({
            text = tr("action.apply"),
            variant = active and "outline" or "ghost",
            controlSize = "sm",
            enabled = available and not busy and pending == nil,
            tooltip = available and tr("profiles.apply_tip", { label = displayLabel })
                or (profile.reason or tr("profiles.unavailable_tip")),
            onClick = function() applyProfilePreview(profile.name, displayLabel) end,
        }))
        if not profile.builtin then
            table.insert(actions, ui.button({
                glyph = "trash",
                variant = "ghost",
                controlSize = "sm",
                enabled = not busy and pending == nil,
                tooltip = tr("action.delete_profile"),
                onClick = function()
                    deleteConfirm = profile.name
                    render()
                end,
            }))
        end
    end

    local chips = {}
    if active then
        table.insert(chips, badge(tr("profiles.active_badge"), "primary"))
    end
    if not available then
        table.insert(chips, badge(tr("profiles.unavailable_badge"), "error"))
    end
    if profile.builtin then
        table.insert(chips, badge(tr("profiles.builtin_badge"), "on_surface_variant"))
    end

    return ui.column({
        key = "profile-" .. profile.name,
        gap = 5,
        fill = active and "primary/0.05" or "surface_container/0.10",
        border = active and "primary/0.28" or "outline_variant/0.22",
        borderWidth = 1,
        radius = 9,
        padding = 7,
        opacity = available and 1 or 0.70,
    }, {
        ui.row({ gap = 8, align = "center" }, {
            buildMap(profile.layout or {}, 76, 44, false),
            ui.column({ gap = 2, flexGrow = 1 }, {
                ui.row({ gap = 5, align = "center" }, {
                    ui.label({
                        text = strings.profile_label(profile.name, profile.label),
                        fontSize = 12,
                        fontWeight = "bold",
                        color = "on_surface",
                        maxLines = 1,
                    }),
                    table.unpack(chips),
                }),
                ui.label({
                    text = strings.profile_desc(profile),
                    fontSize = 10,
                    color = "on_surface_variant",
                    maxLines = 2,
                }),
                ui.label({
                    text = tr("profiles.meta", {
                        count = tostring(tonumber(profile.output_count) or 0),
                        kind = strings.kind_label(profile.kind or "fixed"),
                    }),
                    fontSize = 9,
                    color = "on_surface_variant",
                    maxLines = 1,
                }),
            }),
            ui.column({ gap = 4, align = "end" }, actions),
        }),
    })
end

local function profilePage()
    local children = {}
    local currentLabel = type(data) == "table" and strings.active_profile(data) or nil
    children[1] = heading(tr("profiles.title"), currentLabel and tr("profiles.active", { label = currentLabel }) or tr("profiles.title"))
    for _, profile in ipairs((type(data) == "table" and data.profiles) or {}) do
        table.insert(children, profileCard(profile))
    end

    children[#children + 1] = sectionBox({
        ui.label({ text = tr("profiles.save_title"), fontSize = 11, fontWeight = "bold", color = "on_surface" }),
        ui.label({
            text = tr("profiles.save_desc"),
            fontSize = 10,
            color = "on_surface_variant",
            maxLines = 2,
        }),
        ui.row({ gap = 6, align = "center" }, {
            ui.input({
                key = "save-name-" .. tostring(saveEpoch),
                placeholder = tr("profiles.name_placeholder"),
                controlSize = "sm",
                flexGrow = 1,
                onChange = function(value)
                    saveName = value
                end,
            }),
            ui.input({
                key = "save-label-" .. tostring(saveEpoch),
                placeholder = tr("profiles.label_placeholder"),
                controlSize = "sm",
                flexGrow = 1,
                onChange = function(value)
                    saveLabel = value
                end,
            }),
            ui.button({
                text = tr("action.save"),
                variant = "outline",
                controlSize = "sm",
                enabled = not busy and pending == nil,
                onClick = function() submitSaveProfile() end,
            }),
        }),
    }, 8, 10)
    return children
end

local function footer()
    local daemon = type(data) == "table" and data.daemon or nil
    local daemonRunning = type(daemon) == "table" and daemon.running == true
    local daemonText = daemonRunning and tr("daemon.running") or tr("daemon.stopped")
    local children = {
        ui.glyph({
            name = daemonRunning and "circle-check" or "alert-triangle",
            size = 11,
            color = daemonRunning and "on_surface_variant" or "error",
        }),
        ui.label({ text = daemonText, fontSize = 9, color = "on_surface_variant", flexGrow = 1, maxLines = 1 }),
    }
    if page == "displays" then
        table.insert(children, ui.button({
            text = tr("action.reset"),
            glyph = "refresh",
            variant = "ghost",
            controlSize = "sm",
            enabled = dirty and not busy and pending == nil,
            tooltip = tr("action.reset_tip"),
            onClick = function()
                syncDraftFromLive()
                dirty = false
                setMessage(nil, false)
                render()
            end,
        }))
        table.insert(children, ui.button({
            text = tr("action.preview_layout"),
            glyph = "check",
            variant = dirty and "secondary" or "ghost",
            controlSize = "sm",
            enabled = dirty and not busy and pending == nil,
            tooltip = tr("layout.preview_tip"),
            onClick = function() applyLayoutPreview() end,
        }))
    end
    return ui.row({ gap = 6, align = "center", paddingH = 2 }, children)
end

render = function()
    local children = { headerBar(), tabs() }
    local note = messageLine()
    if note ~= nil then
        table.insert(children, note)
    end
    local banner = pendingBanner()
    if banner ~= nil then
        table.insert(children, banner)
    end

    if type(data) ~= "table" then
        local loadingChildren = {
            ui.column({
                gap = 8,
                align = "center",
                justify = "center",
                fill = "surface_container/0.18",
                border = "outline_variant/0.35",
                borderWidth = 1,
                radius = 10,
                padding = 24,
            }, {
                ui.glyph({ name = loading and "refresh" or "alert-triangle", size = 20, color = loading and "on_surface_variant" or "error" }),
                ui.label({
                    text = message or (loading and tr("status.loading") or tr("status.no_state")),
                    fontSize = 11,
                    color = messageError and "error" or "on_surface_variant",
                    maxLines = 3,
                }),
            }),
        }
        table.insert(children, ui.scroll({ key = "loading", flexGrow = 1, gap = 8 }, loadingChildren))
    else
        local content = page == "profiles" and profilePage() or displayPage()
        table.insert(children, ui.scroll({ key = page, flexGrow = 1, gap = 8 }, content))
    end
    table.insert(children, footer())
    panel.render(ui.column({ flexGrow = 1, clip = true, padding = 12, gap = 8 }, children))
end

function update()
    if type(pending) ~= "table" then
        return
    end
    local deadline = tonumber(pending.deadline) or 0
    pendingRemaining = math.max(0, math.ceil(deadline - nowSeconds()))
    if pendingRemaining <= 0 then
        pending = nil
        panel.setWantsSecondTicks(false)
        setMessage(tr("message.preview_timed_out"), false)
        refresh(true, true)
        return
    end
    render()
end

function onOpen(context)
    page = context == "profiles" and "profiles" or "displays"
    data = nil
    draft = {}
    selectedPort = nil
    busy = false
    loading = true
    pending = nil
    pendingRemaining = 0
    dirty = false
    advancedOpen = false
    deleteConfirm = nil
    saveName, saveLabel = "", ""
    saveEpoch += 1
    setMessage(nil, false)
    panel.setWantsSecondTicks(false)
    refresh(true, false)
end

function onClose()
    sequence += 1
    busy = false
    loading = false
    pending = nil
    panel.setWantsSecondTicks(false)
end

function onIpc(event, payload)
    if event == "refresh" then
        refresh(false, false)
    elseif event == "page" then
        page = payload == "profiles" and "profiles" or "displays"
        deleteConfirm = nil
        render()
    elseif event == "apply-profile" then
        if type(payload) == "string" and payload ~= "" then
            local label = payload
            for _, profile in ipairs((type(data) == "table" and data.profiles) or {}) do
                if profile.name == payload then
                    label = strings.profile_label(profile.name, profile.label)
                    break
                end
            end
            applyProfilePreview(payload, label)
        end
    elseif event == "preview-layout" then
        local parsed = noctalia.json.decode(payload or "")
        if type(parsed) == "table" then
            draft = parsed
            dirty = true
            ensureSelection()
            applyLayoutPreview()
        end
    elseif event == "confirm" then
        confirmPreview()
    elseif event == "cancel" then
        cancelPreview()
    end
end

function onConfigChanged()
    render()
end
