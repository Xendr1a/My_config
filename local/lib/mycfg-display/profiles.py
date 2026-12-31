"""Profile Manager: built-in dynamic roles, fixed custom layouts, detection and apply orchestration."""
import copy
import json
import time

import backend
import config
import layout
from config import Problem


def annotate_monitors(store, monitors=None):
    prefixes = tuple(store.get("internal_prefixes") or ["eDP-", "LVDS-", "DSI-"])
    if monitors is None:
        return backend.read_monitors(prefixes)
    result = []
    for monitor in monitors:
        item = dict(monitor)
        item["is_internal"] = layout.is_internal(item["name"], prefixes)
        item["is_internal_default"] = item["is_internal"]
        result.append(item)
    return result


def load(create=True, monitors=None):
    store = config.load_store(create=create, monitors=None)
    if monitors is None:
        try:
            monitors = backend.read_monitors(tuple(store.get("internal_prefixes") or ["eDP-", "LVDS-", "DSI-"]))
        except Problem:
            monitors = None
    if create and monitors:
        changed = False
        custom = store.get("profiles", {}).get("custom")
        if isinstance(custom, dict) and custom.get("kind") == "fixed" and not custom.get("outputs"):
            custom["outputs"] = layout.layout_from_monitors(monitors)
            changed = True
        if store.get("active") is None:
            active = detect_active(store, monitors)
            if active:
                store["active"] = active
                changed = True
        if changed:
            config.save_store(store, backup=True)
    return store, monitors


def profiles_order(store):
    return list(store.get("profiles", {}).keys())


def is_fixed(spec):
    return spec.get("kind") == "fixed"


def base_spec(monitor):
    enabled = not monitor.get("disabled", False)
    spec = {
        "enabled": enabled,
        "mode": layout.canonical_mode(monitor) if enabled and monitor.get("width", 0) > 0 else "preferred",
        "scale": float(monitor.get("scale", 1.0) or 1.0),
        "transform": int(monitor.get("transform", 0) or 0),
        "x": int(monitor.get("x", 0) or 0),
        "y": int(monitor.get("y", 0) or 0),
        "vrr": bool(monitor.get("vrr", False)),
        "mirror": monitor.get("mirror_of") or None,
    }
    return spec


def _overrides(spec, port, role):
    merged = {}
    raw = spec.get("overrides") or {}
    if isinstance(raw, dict):
        for key in (role, port):
            value = raw.get(key)
            if isinstance(value, dict):
                merged.update({k: v for k, v in value.items() if v is not None})
    return merged


def _apply_overrides(spec, overrides):
    for key in ("mode", "scale", "transform", "vrr", "x", "y"):
        if key in overrides:
            spec[key] = overrides[key]


def resolve_profile(name, store, monitors=None):
    """Resolve a profile into a complete layout for all currently connected monitors."""
    if name not in store.get("profiles", {}):
        raise Problem(f"未知布局方案：{name}")
    spec = store["profiles"][name]
    monitors = annotate_monitors(store, monitors)
    if not monitors:
        raise Problem("没有已连接的显示器")
    by_name = {m["name"]: m for m in monitors}
    internal = [m["name"] for m in monitors if m["is_internal"]]
    external = [m["name"] for m in monitors if not m["is_internal"]]
    kind = spec.get("kind")
    base = {m["name"]: base_spec(m) for m in monitors}
    result = copy.deepcopy(base)
    for item in result.values():
        item["enabled"] = False
        item["mirror"] = None
        item["x"] = 0
        item["y"] = 0

    if kind == "internal-only":
        if not internal:
            raise Problem("未检测到内置屏，无法应用仅内屏方案")
        x = 0
        for port in internal:
            result[port] = copy.deepcopy(base[port])
            result[port]["enabled"] = True
            result[port]["mirror"] = None
            overrides = _overrides(spec, port, "internal")
            _apply_overrides(result[port], overrides)
            if "x" not in overrides:
                result[port]["x"] = x
            if "y" not in overrides:
                result[port]["y"] = 0
            x += layout.logical_size(by_name[port], result[port])[0]
    elif kind == "external-only":
        if not external:
            raise Problem("未检测到外接屏，保持当前布局")
        x = 0
        for port in external:
            result[port] = copy.deepcopy(base[port])
            result[port]["enabled"] = True
            result[port]["mirror"] = None
            overrides = _overrides(spec, port, "external")
            _apply_overrides(result[port], overrides)
            if "x" not in overrides:
                result[port]["x"] = x
            if "y" not in overrides:
                result[port]["y"] = 0
            x += layout.logical_size(by_name[port], result[port])[0]
    elif kind == "extend":
        if not external:
            raise Problem("扩展桌面方案需要外接屏；当前只有内置屏")
        for port in internal + external:
            result[port] = copy.deepcopy(base[port])
            result[port]["enabled"] = True
            result[port]["mirror"] = None
            _apply_overrides(result[port], _overrides(spec, port, "internal" if port in internal else "external"))
        layout.arrange_extend(result, monitors)
    elif kind == "mirror":
        if len(monitors) < 2:
            raise Problem("镜像方案需要至少两块已连接显示器")
        for port in by_name:
            result[port] = copy.deepcopy(base[port])
            result[port]["enabled"] = True
            result[port]["mirror"] = None
            _apply_overrides(result[port], _overrides(spec, port, "internal" if port in internal else "external"))
        layout.arrange_mirror(result, monitors)
    elif kind == "fixed":
        saved = spec.get("outputs") or {}
        if not isinstance(saved, dict):
            raise Problem(f"方案 {name} 的 outputs 无效")
        for port in by_name:
            block = saved.get(port)
            if isinstance(block, dict):
                item = copy.deepcopy(base[port])
                if "enabled" in block:
                    item["enabled"] = bool(block["enabled"])
                for key in ("mode", "scale", "transform", "x", "y", "vrr", "mirror"):
                    if key in block and block[key] is not None:
                        item[key] = block[key]
                if not item["enabled"]:
                    item["mirror"] = None
                result[port] = item
            else:
                result[port] = copy.deepcopy(base[port])
                result[port]["enabled"] = False
                result[port]["mirror"] = None
            _apply_overrides(result[port], _overrides(spec, port, "internal" if port in internal else "external"))
        if not any(item.get("enabled") for item in result.values()):
            raise Problem("保存的自定义布局里没有已连接且启用的输出")
    else:
        raise Problem(f"方案 {name} 的 kind 无效：{kind!r}")

    normalized, warnings = layout.validate_layout(result, monitors)
    return {
        "profile": name,
        "label": spec.get("label", name),
        "description": spec.get("description", ""),
        "kind": kind,
        "layout": normalized,
        "monitors": monitors,
        "warnings": warnings,
    }


def profile_available(name, store, monitors=None):
    try:
        resolve_profile(name, store, monitors)
        return True, ""
    except Problem as error:
        return False, str(error)


def _same_layout(live, desired, monitors, kind):
    by_name = {m["name"]: m for m in monitors}
    if set(live) != set(desired):
        return False
    for name, a in live.items():
        b = desired[name]
        if bool(a.get("enabled")) != bool(b.get("enabled")):
            return False
        if not a.get("enabled"):
            continue
        m = by_name.get(name)
        if m is None:
            return False
        if b.get("mirror"):
            if (a.get("mirror") or None) != b.get("mirror"):
                return False
            continue
        if a.get("mirror"):
            return False
        if int(a.get("x", 0)) != int(b.get("x", 0)) or int(a.get("y", 0)) != int(b.get("y", 0)):
            return False
        if abs(float(a.get("scale", 1)) - float(b.get("scale", 1))) > 0.001:
            return False
        if int(a.get("transform", 0)) != int(b.get("transform", 0)):
            return False
        if bool(a.get("vrr")) != bool(b.get("vrr")):
            return False
        if b.get("mode") not in layout.SPECIAL_MODES:
            parsed = layout.parse_mode(b.get("mode"))
            if parsed and "width" in parsed:
                if (m.get("width"), m.get("height")) != (parsed["width"], parsed["height"]) \
                        or abs(float(m.get("refresh", 0)) - parsed["refresh"]) > 0.5:
                    return False
        elif b.get("mode") == "preferred":
            pass
    return True


def detect_active(store, monitors=None):
    monitors = annotate_monitors(store, monitors)
    live = layout.layout_from_monitors(monitors)
    order = profiles_order(store)
    recorded = store.get("active")
    candidates = [recorded] if recorded in order else []
    candidates += [name for name in order if name != recorded]
    for name in candidates:
        try:
            resolved = resolve_profile(name, store, monitors)
        except Problem:
            continue
        if _same_layout(live, resolved["layout"], monitors, resolved["kind"]):
            return name
    return None


def profile_summary(name, store, monitors=None):
    monitors = annotate_monitors(store, monitors)
    spec = store["profiles"][name]
    available, reason = profile_available(name, store, monitors)
    layout_spec = None
    enabled_count = 0
    if available:
        try:
            resolved = resolve_profile(name, store, monitors)
            layout_spec = resolved["layout"]
            enabled_count = sum(1 for item in layout_spec.values() if item.get("enabled"))
        except Problem:
            available = False
    return {
        "name": name,
        "label": spec.get("label", name),
        "description": spec.get("description", ""),
        "kind": spec.get("kind"),
        "builtin": bool(spec.get("builtin")),
        "available": available,
        "reason": reason,
        "active": name == store.get("active"),
        "output_count": enabled_count,
        "layout": layout_spec,
    }


def list_profiles(store, monitors=None):
    monitors = annotate_monitors(store, monitors)
    active = detect_active(store, monitors)
    items = []
    for name in profiles_order(store):
        entry = profile_summary(name, store, monitors)
        entry["active"] = name == active
        items.append(entry)
    return {"profiles": items, "active": active, "monitors": monitors}


def touch_apply_state(store, monitors, profile_name, *, source="manual"):
    external = sorted(m["name"] for m in monitors if not m.get("is_internal"))
    config.write_json(config.hotplug_state_file(), {
        "external_set": external,
        "profile": profile_name,
        "updated_at": time.strftime("%FT%T"),
    }, backup=False)
    config.write_json(config.apply_marker_file(), {
        "time": time.time(),
        "profile": profile_name,
        "external_set": external,
        "source": source,
    }, backup=False)


def apply_profile(name, store, monitors=None, *, persist=True, log=None, source="manual"):
    if name not in store.get("profiles", {}):
        raise Problem(f"未知布局方案：{name}")
    monitors = annotate_monitors(store, monitors)
    resolved = resolve_profile(name, store, monitors)
    result = backend.apply_layout(resolved["layout"], resolved["monitors"], allow_overlap=False, log=log)
    final_monitors = result["monitors"]
    if persist:
        store["active"] = name
        config.save_store(store, backup=True)
    touch_apply_state(store, final_monitors, name, source=source)
    return {
        "profile": name,
        "label": resolved["label"],
        "description": resolved["description"],
        "kind": resolved["kind"],
        "changed": result["changed"],
        "warnings": result["warnings"] + resolved["warnings"],
        "layout": result["layout"],
        "outputs": final_monitors,
        "monitors": final_monitors,
        "active": name,
        "persisted": bool(persist),
    }


def cycle_target(store, monitors=None):
    monitors = annotate_monitors(store, monitors)
    active = detect_active(store, monitors)
    available = [name for name in profiles_order(store) if profile_available(name, store, monitors)[0]]
    if not available:
        raise Problem("当前连接的显示器没有可用布局方案")
    if active in available:
        target = available[(available.index(active) + 1) % len(available)]
    else:
        target = available[0]
    return target, active, available


def cycle_profile(store, monitors=None, *, persist=True, log=None):
    monitors = annotate_monitors(store, monitors)
    target, active, available = cycle_target(store, monitors)
    result = apply_profile(target, store, monitors, persist=persist, log=log)
    result["previous"] = active
    return result


def save_current(store, name, monitors=None, *, label=None, description=None, set_active=True, overwrite=True):
    if not config.NAME_RE.match(name or ""):
        raise Problem("方案名只能包含字母、数字、点、下划线和连字符，长度 1-40")
    monitors = annotate_monitors(store, monitors)
    if not monitors:
        raise Problem("没有已连接的显示器，无法保存布局")
    if name in store["profiles"] and not overwrite:
        raise Problem(f"方案已存在：{name}")
    existing = store["profiles"].get(name, {})
    outputs = layout.layout_from_monitors(monitors)
    spec = {
        "label": label or existing.get("label") or name,
        "description": description if description is not None else existing.get("description", "Saved from live layout"),
        "kind": "fixed",
        "outputs": outputs,
    }
    if existing.get("builtin"):
        spec["builtin"] = True
    store["profiles"][name] = spec
    if set_active:
        store["active"] = name
    config.save_store(store, backup=True)
    return {"name": name, "label": spec["label"], "description": spec["description"], "outputs": outputs, "active": store.get("active")}


def update_profile(store, name, *, label=None, description=None, outputs=None, set_active=None):
    if name not in store["profiles"]:
        raise Problem(f"未知布局方案：{name}")
    spec = store["profiles"][name]
    if label is not None:
        if not isinstance(label, str) or not label.strip():
            raise Problem("方案标题不能为空")
        spec["label"] = label.strip()
    if description is not None:
        spec["description"] = str(description)
    if outputs is not None:
        if not isinstance(outputs, dict):
            raise Problem("方案 outputs 必须是对象")
        spec["outputs"] = outputs
        if spec.get("kind") != "fixed":
            spec["kind"] = "fixed"
    if set_active is not None and set_active:
        store["active"] = name
    config.save_store(store, backup=True)
    return {"name": name, "profile": spec, "active": store.get("active")}


def delete_profile(store, name):
    if name not in store["profiles"]:
        raise Problem(f"未知布局方案：{name}")
    if len(store["profiles"]) <= 1:
        raise Problem("至少保留一个布局方案")
    store["profiles"].pop(name)
    if store.get("active") == name:
        store["active"] = None
    config.save_store(store, backup=True)
    return {"deleted": name, "active": store.get("active")}


def clone_profile(store, source, name, *, label=None):
    if source not in store["profiles"]:
        raise Problem(f"未知布局方案：{source}")
    if not config.NAME_RE.match(name or ""):
        raise Problem("方案名只能包含字母、数字、点、下划线和连字符，长度 1-40")
    if name in store["profiles"]:
        raise Problem(f"方案已存在：{name}")
    spec = copy.deepcopy(store["profiles"][source])
    spec["label"] = label or spec.get("label", source) + " copy"
    spec["builtin"] = False
    store["profiles"][name] = spec
    config.save_store(store, backup=True)
    return {"name": name, "profile": spec}


def preview_profile(store, profile_name, monitors=None):
    resolved = resolve_profile(profile_name, store, monitors)
    return resolved["layout"]
