"""Display Discovery + Controller for Hyprland (hyprctl / monitor rules / socket discovery)."""
import json
import os
import re
import subprocess
import time
from pathlib import Path

import layout
from config import Problem

PORT_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
IPC_TIMEOUT = 4.0
DEFAULT_INTERNAL_PREFIXES = ("eDP-", "LVDS-", "DSI-")


def hyprctl_bin():
    return os.environ.get("MYCFG_HYPRCTL_BIN", "hyprctl")


def runtime_dir():
    return os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"


def find_socket2():
    override = os.environ.get("MYCFG_DISPLAY_SOCKET2")
    if override:
        return override if os.path.exists(override) else None
    runtime = runtime_dir()
    signature = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
    if signature:
        candidate = Path(runtime) / "hypr" / signature / ".socket2.sock"
        if candidate.exists():
            return str(candidate)
    root = Path(runtime) / "hypr"
    if root.is_dir():
        candidates = sorted(root.glob("*/.socket2.sock"), key=lambda p: p.stat().st_mtime, reverse=True)
        if candidates:
            return str(candidates[0])
    return None


def hypr_env():
    env = dict(os.environ)
    env["LC_ALL"] = "C"
    if not env.get("HYPRLAND_INSTANCE_SIGNATURE") or not (Path(runtime_dir()) / "hypr" /
            env["HYPRLAND_INSTANCE_SIGNATURE"] / ".socket2.sock").exists():
        socket = find_socket2()
        if socket:
            signature = Path(socket).parent.name
            if (Path(runtime_dir()) / "hypr" / signature).is_dir():
                env["HYPRLAND_INSTANCE_SIGNATURE"] = signature
    return env


def hyprctl(*args, timeout=IPC_TIMEOUT):
    try:
        result = subprocess.run([hyprctl_bin(), *args], capture_output=True, text=True,
                                encoding="utf-8", errors="replace", timeout=timeout, env=hypr_env())
    except OSError as error:
        raise Problem(f"无法执行 hyprctl：{error}") from error
    except subprocess.TimeoutExpired as error:
        raise Problem(f"hyprctl {' '.join(args)} 超时") from error
    if result.returncode != 0:
        message = (result.stderr or result.stdout or "").strip() or f"退出码 {result.returncode}"
        raise Problem(f"hyprctl {' '.join(args)} 失败：{message}")
    return result


def parse_available_modes(values):
    modes = []
    for text in values or []:
        if not isinstance(text, str):
            continue
        parsed = layout.parse_mode(text)
        if not parsed or "width" not in parsed:
            continue
        modes.append({
            "width": parsed["width"],
            "height": parsed["height"],
            "refresh": parsed["refresh"],
            "raw": layout.format_mode(parsed["width"], parsed["height"], parsed["refresh"]),
        })
    return modes


def _normalize_monitor(item, prefixes=DEFAULT_INTERNAL_PREFIXES):
    if not isinstance(item, dict) or not isinstance(item.get("name"), str) or not item["name"]:
        raise Problem("Hyprland 返回了无效的显示器条目")
    name = item["name"]
    try:
        width = int(item.get("width", 0) or 0)
        height = int(item.get("height", 0) or 0)
        refresh = round(float(item.get("refreshRate", 0.0) or 0.0), 3)
        scale = float(item.get("scale", 1.0) or 1.0)
        x = int(item.get("x", 0) or 0)
        y = int(item.get("y", 0) or 0)
        transform = int(item.get("transform", 0) or 0)
    except (TypeError, ValueError) as error:
        raise Problem(f"Hyprland 显示器 {name} 的字段无效") from error
    modes = parse_available_modes(item.get("availableModes"))
    disabled = bool(item.get("disabled", False))
    mirror_raw = item.get("mirrorOf")
    mirror_of = None if mirror_raw in (None, "", "none", "None", "0") else str(mirror_raw)
    physical_w = int(item.get("physicalWidth", 0) or 0)
    physical_h = int(item.get("physicalHeight", 0) or 0)
    logical_w = int(round(width / scale)) if scale > 0 else width
    logical_h = int(round(height / scale)) if scale > 0 else height
    if transform in (1, 3, 5, 7):
        logical_w, logical_h = logical_h, logical_w
    make = str(item.get("make") or "").strip()
    model = str(item.get("model") or "").strip()
    label = " ".join(part for part in (make, model) if part) or str(item.get("description") or name)
    return {
        "name": name,
        "id": item.get("id"),
        "description": str(item.get("description") or ""),
        "label": label,
        "make": make,
        "model": model,
        "serial": str(item.get("serial") or ""),
        "width": width,
        "height": height,
        "refresh": refresh,
        "scale": scale,
        "x": x,
        "y": y,
        "transform": transform,
        "focused": bool(item.get("focused", False)),
        "disabled": disabled,
        "dpms_status": bool(item.get("dpmsStatus", True)),
        "vrr": bool(item.get("vrr", False)),
        "mirror_of": mirror_of,
        "physical_width": physical_w,
        "physical_height": physical_h,
        "logical_width": logical_w,
        "logical_height": logical_h,
        "available_modes": modes,
        "is_internal": layout.is_internal(name, prefixes),
        "is_internal_default": layout.is_internal(name, DEFAULT_INTERNAL_PREFIXES),
        "current_mode": layout.canonical_mode({"width": width, "height": height, "refresh": refresh,
                                               "available_modes": modes}) if width > 0 else "preferred",
        "raw": item,
    }


def read_monitors(prefixes=DEFAULT_INTERNAL_PREFIXES):
    result = hyprctl("monitors", "all", "-j")
    try:
        raw = json.loads(result.stdout)
    except (ValueError, TypeError) as error:
        raise Problem("无法解析 hyprctl monitors all -j 的输出") from error
    if not isinstance(raw, list):
        raise Problem("hyprctl monitors all -j 返回的不是列表")
    monitors = [_normalize_monitor(item, prefixes) for item in raw]
    monitors.sort(key=lambda item: item["name"])
    return monitors


def hypr_version():
    result = hyprctl("version")
    text = result.stdout.strip().splitlines()
    first = text[0] if text else ""
    match = re.search(r"Hyprland\s+([0-9][^\s]*)", first)
    return match.group(1) if match else first


def layout_from_monitors(monitors):
    return layout.layout_from_monitors(monitors)


def snapshot_live(monitors=None):
    monitors = monitors if monitors is not None else read_monitors()
    return layout.layout_from_monitors(monitors)


def rule_for(name, spec):
    # Kept for diagnostics/tests; runtime uses monitor_lua() because Hyprland 0.57 Lua config has no `keyword monitor`.
    if not isinstance(name, str) or not PORT_RE.match(name):
        raise Problem(f"无效的输出名：{name!r}")
    if not spec.get("enabled", True):
        return f"{name},disable"
    mode = spec.get("mode", "preferred")
    if not isinstance(mode, str) or not re.match(r"^[0-9]+x[0-9]+@[0-9.]+$", mode) and mode not in layout.SPECIAL_MODES:
        raise Problem(f"输出 {name} 的模式无效：{mode!r}")
    x, y = int(spec.get("x", 0)), int(spec.get("y", 0))
    pos = f"{x}x{y}"
    scale = layout.fmt_scale(spec.get("scale", 1))
    parts = [name, mode, pos, scale]
    transform = int(spec.get("transform", 0) or 0)
    if transform:
        parts += ["transform", str(transform)]
    mirror = spec.get("mirror")
    if mirror:
        if not PORT_RE.match(str(mirror)):
            raise Problem(f"输出 {name} 的镜像目标无效：{mirror!r}")
        parts += ["mirror", str(mirror)]
    parts += ["vrr", "1" if spec.get("vrr") else "0"]
    return ",".join(parts)


def _lua_string(value):
    return json.dumps(str(value), ensure_ascii=True)


def monitor_lua(name, spec):
    """Hyprland 0.57 Lua config: runtime monitor changes go through hl.monitor() in `hyprctl eval`."""
    if not isinstance(name, str) or not PORT_RE.match(name):
        raise Problem(f"无效的输出名：{name!r}")
    if not spec.get("enabled", True):
        return f"hl.monitor({{ output = {_lua_string(name)}, disabled = true }})"
    mode = spec.get("mode", "preferred")
    if not isinstance(mode, str) or not (re.match(r"^[0-9]+x[0-9]+@[0-9.]+$", mode) or mode in layout.SPECIAL_MODES):
        raise Problem(f"输出 {name} 的模式无效：{mode!r}")
    x, y = int(spec.get("x", 0)), int(spec.get("y", 0))
    fields = [
        f"output = {_lua_string(name)}",
        "disabled = false",
        f"mode = {_lua_string(mode)}",
        f"position = {_lua_string(f'{x}x{y}')}",
        f"scale = {float(spec.get('scale', 1)):.4f}".rstrip("0").rstrip("."),
    ]
    transform = int(spec.get("transform", 0) or 0)
    # Always send transform (0 = normal) so a previous rotation is cleared.
    fields.append(f"transform = {transform}")
    mirror = spec.get("mirror") or ""
    if mirror and not PORT_RE.match(str(mirror)):
        raise Problem(f"输出 {name} 的镜像目标无效：{mirror!r}")
    # Always send mirror, using an empty string to clear a previous mirror rule.
    fields.append(f"mirror = {_lua_string(mirror)}")
    fields.append(f"vrr = {1 if spec.get('vrr') else 0}")
    return "hl.monitor({ " + ", ".join(fields) + " })"


def _apply_monitor_rule(name, spec):
    code = monitor_lua(name, spec)
    result = hyprctl("eval", code)
    output = ((result.stdout or "") + " " + (result.stderr or "")).strip()
    if re.search(r"\b(error|invalid|failed|unexpected)\b", output, re.I):
        raise Problem(f"Hyprland 拒绝 monitor 规则（{name}）：{output[:200]}")


def _monitors_by_name(monitors):
    return {item["name"]: item for item in monitors}


def _verify_enabled(monitors, spec, original):
    if spec["enabled"]:
        if monitors.get("disabled"):
            return f"{name_of(spec, monitors)} 未启用"
        return None
    if not monitors.get("disabled"):
        return f"{name_of(spec, monitors)} 未关闭"
    return None


def name_of(spec, monitor):
    return monitor.get("name")


def _verify_desired(final, normalized, original_by_name):
    problems = []
    for name, spec in normalized.items():
        monitor = final.get(name)
        if monitor is None:
            problems.append(f"{name} 应用后不在 monitors 列表")
            continue
        if spec["enabled"] and monitor.get("disabled"):
            problems.append(f"{name} 仍处于关闭状态")
            continue
        if not spec["enabled"] and not monitor.get("disabled"):
            problems.append(f"{name} 仍处于关闭状态（期望关闭）")
            continue
        if not spec["enabled"]:
            continue
        mirror = spec.get("mirror")
        if mirror:
            # Hyprland reports mirrorOf as the source monitor's numeric ID (e.g. "0"), not its port name.
            if not monitor.get("mirror_of"):
                problems.append(f"{name} 未进入镜像状态（期望镜像到 {mirror}）")
            continue
        if spec["mode"] not in layout.SPECIAL_MODES:
            parsed = layout.parse_mode(spec["mode"])
            if parsed and "width" in parsed:
                if (monitor.get("width"), monitor.get("height")) != (parsed["width"], parsed["height"]) \
                        or abs(monitor.get("refresh", 0.0) - parsed["refresh"]) > 0.5:
                    problems.append(
                        f"{name} 模式未生效：期望 {spec['mode']}，实际 {monitor.get('width')}x{monitor.get('height')}@{monitor.get('refresh')}Hz")
        if abs(float(monitor.get("scale", 1.0)) - float(spec["scale"])) > 0.01:
            problems.append(f"{name} 缩放未生效：期望 {spec['scale']}，实际 {monitor.get('scale')}")
        if int(monitor.get("transform", 0)) != int(spec["transform"]):
            problems.append(f"{name} 旋转未生效：期望 {spec['transform']}，实际 {monitor.get('transform')}")
        if (int(monitor.get("x", 0)), int(monitor.get("y", 0))) != (int(spec["x"]), int(spec["y"])):
            problems.append(f"{name} 位置未生效：期望 ({spec['x']},{spec['y']})，实际 ({monitor.get('x')},{monitor.get('y')})")
        if bool(monitor.get("vrr", False)) != bool(spec["vrr"]):
            problems.append(f"{name} VRR 未生效：期望 {bool(spec['vrr'])}，实际 {bool(monitor.get('vrr'))}")
        if monitor.get("mirror_of"):
            problems.append(f"{name} 仍处于镜像状态（{monitor.get('mirror_of')}）")
    return problems


def _apply_internal(normalized, monitors, *, verify=True, raise_on_mismatch=True):
    """Apply normalized rules: enable targets first, then disable non-targets. Returns final monitors."""
    by_name = _monitors_by_name(monitors)
    enabled = [(name, spec) for name, spec in normalized.items() if spec["enabled"]]
    disabled = [(name, spec) for name, spec in normalized.items() if not spec["enabled"]]
    # Enable/configure targets first. External-origin first if present for stable positioning.
    enabled.sort(key=lambda item: (0 if not by_name.get(item[0], {}).get("is_internal") else 1, item[0]))
    original = {m["name"]: m for m in monitors}
    for name, spec in enabled:
        if name not in by_name:
            continue
        _apply_monitor_rule(name, spec)
    time.sleep(0.15)
    current = read_monitors()
    current_by = _monitors_by_name(current)
    lit_targets = [name for name, _ in enabled if name in current_by and not current_by[name].get("disabled")]
    if not lit_targets:
        raise Problem("目标布局没有任何输出成功点亮，未关闭现有屏幕")
    for name, spec in disabled:
        if name not in by_name:
            continue
        current_now = _monitors_by_name(read_monitors())
        if name in current_now and current_now[name].get("disabled"):
            continue
        lit = [m for m in current_now.values() if not m.get("disabled")]
        if len(lit) <= 1 and name not in [n for n, _ in enabled]:
            raise Problem(f"关闭 {name} 会让所有屏幕熄灭，已中止")
        _apply_monitor_rule(name, spec)
    time.sleep(0.15)
    final = read_monitors()
    if verify:
        problems = _verify_desired(_monitors_by_name(final), normalized, original)
        if problems and raise_on_mismatch:
            raise Problem("；".join(problems))
    return final


def apply_layout(layout_spec, monitors=None, *, allow_overlap=False, log=None):
    """Apply a layout to Hyprland runtime, verify it, and roll back to the prior snapshot on failure."""
    current = monitors if monitors is not None else read_monitors()
    snapshot = layout_from_monitors(current)
    normalized, warnings = layout.validate_layout(layout_spec, current, allow_overlap=allow_overlap)
    if _equivalent(normalized, snapshot):
        return {"changed": False, "snapshot": snapshot, "layout": normalized, "monitors": current,
                "warnings": warnings, "actions": []}
    try:
        final = _apply_internal(normalized, current)
    except Exception as error:  # noqa: BLE001 - always attempt rollback
        if log:
            log(f"应用布局失败：{error}；恢复应用前快照")
        try:
            restore_snapshot(snapshot, current, log=log)
        except Exception as rollback_error:  # noqa: BLE001
            if log:
                log(f"回滚也失败：{rollback_error}")
            raise Problem(f"应用布局失败（{error}），且回滚失败：{rollback_error}") from error
        if isinstance(error, Problem):
            raise Problem(f"应用布局失败并已回滚：{error}") from error
        raise Problem(f"应用布局失败并已回滚：{error!r}") from error
    return {"changed": True, "snapshot": snapshot, "layout": normalized, "monitors": final,
            "warnings": warnings, "actions": []}


def _equivalent(a, b):
    if set(a) != set(b):
        return False
    for name in a:
        x, y = a[name], b[name]
        if bool(x.get("enabled")) != bool(y.get("enabled")):
            return False
        if not x.get("enabled"):
            continue
        if x.get("mode") != y.get("mode") or abs(float(x["scale"]) - float(y["scale"])) > 0.001 \
                or int(x["transform"]) != int(y["transform"]) or int(x["x"]) != int(y["x"]) \
                or int(x["y"]) != int(y["y"]) or bool(x.get("vrr")) != bool(y.get("vrr")) \
                or (x.get("mirror") or None) != (y.get("mirror") or None):
            return False
    return True


def restore_snapshot(snapshot, monitors=None, log=None):
    """Best-effort restore of a previously captured live snapshot; never leaves all outputs dark."""
    current = monitors if monitors is not None else read_monitors()
    by_name = _monitors_by_name(current)
    filtered = {}
    for name, spec in snapshot.items():
        if name not in by_name:
            continue
        item = dict(spec)
        # Snapshot mode from a disabled monitor may be 'preferred'; keep as-is.
        filtered[name] = item
    if not filtered:
        raise Problem("没有可恢复的输出（原输出均已断开）")
    enabled = [name for name, spec in filtered.items() if spec.get("enabled")]
    if not enabled:
        # The previously enabled output(s) disconnected; light the internal (or first) output instead.
        internal = [m["name"] for m in current if m.get("is_internal")]
        fallback = internal[0] if internal else current[0]["name"]
        mon = by_name[fallback]
        filtered[fallback] = {
            "enabled": True,
            "mode": layout.canonical_mode(mon) if mon.get("width", 0) > 0 else "preferred",
            "scale": float(mon.get("scale", 1.0) or 1.0),
            "transform": int(mon.get("transform", 0) or 0),
            "x": 0, "y": 0, "vrr": bool(mon.get("vrr", False)), "mirror": None,
        }
    # Outputs that were connected at capture time but are absent now are skipped; newly connected outputs are untouched.
    final = _apply_internal(filtered, current, verify=False, raise_on_mismatch=False)
    lit = [m for m in final if not m.get("disabled")]
    if not lit:
        raise Problem("回滚后没有任何点亮的输出")
    if log:
        log("已恢复应用前布局")
    return final


def snapshot_is_valid(snapshot):
    return isinstance(snapshot, dict) and bool(snapshot)


def dispatch_focus(name):
    try:
        hyprctl("dispatch", "focusmonitor", name, timeout=2)
        return True
    except Problem:
        return False


def notify(msg):
    try:
        hyprctl("notify", "2", "2500", "rgb(a8b8ff)", "Displays", msg, timeout=2)
    except Problem:
        pass
