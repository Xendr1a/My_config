--!nonstrict
-- Shared display UI wording helpers. Strings live in translations/{en,zh-Hans}.json;
-- Noctalia loads en.json then overlays the current UI language.

local tr = noctalia.tr
local M = {}

local BUILTIN = {
    laptop = true,
    external = true,
    extend = true,
    mirror = true,
    custom = true,
}

local KIND_KEYS = {
    ["internal-only"] = true,
    ["external-only"] = true,
    ["extend"] = true,
    ["mirror"] = true,
    ["fixed"] = true,
}

local PROFILE_ICONS = {
    ["internal-only"] = "device-laptop",
    ["external-only"] = "device-tv",
    ["extend"] = "device-desktop",
    ["mirror"] = "layout-grid",
    ["fixed"] = "device-desktop",
}

function M.profile_label(name, fallback)
    if type(name) == "string" and BUILTIN[name] then
        return tr("profile." .. name)
    end
    if type(fallback) == "string" and fallback ~= "" then
        return fallback
    end
    if type(name) == "string" and name ~= "" then
        return name
    end
    return tr("profile.custom")
end

function M.profile_desc(profile)
    if type(profile) ~= "table" then
        return ""
    end
    local name = profile.name
    if profile.builtin and type(name) == "string" and BUILTIN[name] then
        return tr("profile.desc." .. name)
    end
    local desc = profile.description or ""
    if desc == "Saved from live layout" then
        return tr("profile.desc.saved")
    end
    return desc
end

function M.kind_label(kind)
    if type(kind) == "string" and KIND_KEYS[kind] then
        return tr("kind." .. kind)
    end
    return tostring(kind or "")
end

function M.active_profile(status)
    if type(status) ~= "table" then
        return nil, nil
    end
    for _, profile in ipairs(type(status.profiles) == "table" and status.profiles or {}) do
        if profile.name == status.active then
            return M.profile_label(profile.name, profile.label), profile
        end
    end
    if type(status.active) == "string" and BUILTIN[status.active] then
        return M.profile_label(status.active, status.active_label), nil
    end
    return M.profile_label(nil, status.active_label or status.active), nil
end

function M.summary(status)
    if type(status) ~= "table" then
        return nil
    end
    local outputs = type(status.outputs) == "table" and status.outputs or {}
    local enabled = 0
    for _, output in ipairs(outputs) do
        if not output.disabled then
            enabled = enabled + 1
        end
    end
    local label, profile = M.active_profile(status)
    local icon = "device-desktop"
    if profile ~= nil and type(profile.kind) == "string" and PROFILE_ICONS[profile.kind] then
        icon = PROFILE_ICONS[profile.kind]
    elseif status.active == "laptop" then
        icon = "device-laptop"
    elseif status.active == "external" then
        icon = "device-tv"
    elseif status.active == "mirror" then
        icon = "layout-grid"
    end
    return {
        active = status.active,
        active_label = label,
        monitors = enabled > 0 and enabled or #outputs,
        connected = #outputs,
        pending = status.pending ~= nil,
        icon = icon,
    }
end

return M
