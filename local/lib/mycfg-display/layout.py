"""Layout Engine: geometry, snapping, arrangement and validation for Hyprland monitor rules."""
import math
import re

from config import Problem

MODE_RE = re.compile(r"^(\d+)x(\d+)@([0-9]+(?:\.[0-9]+)?)(?:Hz)?$")
SPECIAL_MODES = ("preferred", "highres", "highrr", "maxwidth")
RULES_SPECIAL_MODE = SPECIAL_MODES
TRANSFORM_NAMES = ("Normal", "90°", "180°", "270°", "Flipped", "Flipped 90°", "Flipped 180°", "Flipped 270°")


def is_internal(name, prefixes=("eDP-", "LVDS-", "DSI-")):
    return any(str(name).startswith(str(prefix)) for prefix in (prefixes or ()))


def parse_mode(text):
    if not isinstance(text, str) or not text.strip():
        return None
    text = text.strip()
    if text in SPECIAL_MODES:
        return {"special": text, "raw": text}
    match = MODE_RE.match(text)
    if not match:
        return None
    width, height, refresh = int(match.group(1)), int(match.group(2)), float(match.group(3))
    if width <= 0 or height <= 0 or refresh <= 0:
        return None
    return {"width": width, "height": height, "refresh": refresh, "raw": text}


def format_mode(width, height, refresh):
    text = f"{float(refresh):.3f}".rstrip("0").rstrip(".")
    return f"{int(width)}x{int(height)}@{text or '0'}"


def fmt_scale(value):
    text = f"{float(value):.3f}".rstrip("0").rstrip(".")
    return text or "1"


def canonical_mode(monitor, width=None, height=None, refresh=None, *, tolerance=0.25):
    """Match the live mode to one advertised by Hyprland; fall back to a formatted string."""
    if width is None:
        width = monitor.get("width", 0)
    if height is None:
        height = monitor.get("height", 0)
    if refresh is None:
        refresh = monitor.get("refresh", 0.0)
    for item in monitor.get("available_modes", []):
        if item["width"] == int(width) and item["height"] == int(height) \
                and abs(item["refresh"] - float(refresh)) <= tolerance:
            return format_mode(item["width"], item["height"], item["refresh"])
    return format_mode(width, height, refresh)


def validate_mode(monitor, mode):
    """Return canonical mode string for a monitor. Rejects resolutions/refresh not advertised."""
    if mode is None:
        return "preferred"
    text = str(mode).strip()
    if text in SPECIAL_MODES:
        return text
    parsed = parse_mode(text)
    if parsed is None:
        raise Problem(f"{monitor['name']} 模式写法无效：{mode!r}（应为 preferred 或 宽x高@刷新率）")
    matches = [item for item in monitor.get("available_modes", [])
               if item["width"] == parsed["width"] and item["height"] == parsed["height"]
               and abs(item["refresh"] - parsed["refresh"]) <= 0.25]
    if not matches:
        resolutions = sorted({f"{m['width']}x{m['height']}" for m in monitor.get("available_modes", [])})
        rates = sorted({f"{m['refresh']:g}" for m in monitor.get("available_modes", [])
                        if m["width"] == parsed["width"] and m["height"] == parsed["height"]})
        detail = f"可用刷新率：{', '.join(rates)}" if rates else f"可用分辨率：{', '.join(resolutions) or '无'}"
        raise Problem(f"{monitor['name']} 不支持模式 {text}；{detail}")
    best = min(matches, key=lambda item: abs(item["refresh"] - parsed["refresh"]))
    return format_mode(best["width"], best["height"], best["refresh"])


def resolve_mode_dims(monitor, mode):
    """Resolve the pixel dimensions a mode will use (for layout geometry)."""
    if mode is None:
        mode = "preferred"
    text = str(mode)
    if text == "preferred":
        if not monitor.get("disabled") and monitor.get("width", 0) > 0 and monitor.get("height", 0) > 0:
            return monitor["width"], monitor["height"], float(monitor.get("refresh", 0.0))
        modes = monitor.get("available_modes") or []
        if modes:
            first = modes[0]
            return first["width"], first["height"], first["refresh"]
        return monitor.get("width", 0), monitor.get("height", 0), float(monitor.get("refresh", 0.0))
    if text in ("highres", "highrr", "maxwidth"):
        modes = monitor.get("available_modes") or []
        if text == "highres":
            modes = sorted(modes, key=lambda m: (m["width"] * m["height"], m["refresh"]), reverse=True) or modes
        elif text == "highrr":
            modes = sorted(modes, key=lambda m: m["refresh"], reverse=True) or modes
        elif text == "maxwidth":
            modes = sorted(modes, key=lambda m: (m["width"], m["refresh"]), reverse=True) or modes
        if modes:
            return modes[0]["width"], modes[0]["height"], modes[0]["refresh"]
        return monitor.get("width", 0), monitor.get("height", 0), 0.0
    parsed = parse_mode(text)
    if parsed:
        return parsed["width"], parsed["height"], parsed["refresh"]
    return monitor.get("width", 0), monitor.get("height", 0), float(monitor.get("refresh", 0.0))


def logical_size(monitor, spec):
    width, height, _ = resolve_mode_dims(monitor, spec.get("mode", "preferred"))
    scale = float(spec.get("scale", monitor.get("scale", 1.0)) or 1.0)
    if scale <= 0:
        scale = 1.0
    w = int(round(width / scale))
    h = int(round(height / scale))
    transform = int(spec.get("transform", 0) or 0)
    if transform in (1, 3, 5, 7):
        w, h = h, w
    return max(w, 1), max(h, 1)


def layout_from_monitors(monitors):
    result = {}
    for monitor in monitors:
        enabled = not monitor.get("disabled", False)
        mode = canonical_mode(monitor) if enabled and monitor.get("width", 0) > 0 else "preferred"
        result[monitor["name"]] = {
            "enabled": enabled,
            "mode": mode,
            "scale": float(monitor.get("scale", 1.0) or 1.0),
            "transform": int(monitor.get("transform", 0) or 0),
            "x": int(monitor.get("x", 0) or 0),
            "y": int(monitor.get("y", 0) or 0),
            "vrr": bool(monitor.get("vrr", False)),
            "mirror": monitor.get("mirror_of") or None,
        }
    return result


def box_for(monitor, spec):
    width, height = logical_size(monitor, spec)
    return {
        "name": monitor["name"],
        "x": int(spec.get("x", 0)),
        "y": int(spec.get("y", 0)),
        "w": width,
        "h": height,
        "enabled": bool(spec.get("enabled", True)),
        "mirror": spec.get("mirror"),
    }


def boxes_for(layout, monitors, include_disabled=False):
    boxes = []
    for monitor in monitors:
        spec = layout.get(monitor["name"])
        if spec is None:
            continue
        if not include_disabled and (not spec.get("enabled", True) or spec.get("mirror")):
            continue
        boxes.append(box_for(monitor, spec))
    return boxes


def _overlap(a, b):
    return a["x"] < b["x"] + b["w"] and b["x"] < a["x"] + a["w"] \
        and a["y"] < b["y"] + b["h"] and b["y"] < a["y"] + a["h"]


def find_overlaps(layout, monitors):
    boxes = boxes_for(layout, monitors)
    pairs = []
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            if _overlap(a, b):
                pairs.append((a["name"], b["name"]))
    return pairs


def snap_position(name, x, y, layout, monitors, threshold=12):
    """Snap a dragged monitor to edges of other enabled monitors and the origin."""
    boxes = [box for box in boxes_for(layout, monitors) if box["name"] != name]
    monitor = next((m for m in monitors if m["name"] == name), None)
    if monitor is None:
        return int(x), int(y)
    spec = layout.get(name, {})
    width, height = logical_size(monitor, spec)
    cx, cy = int(x), int(y)
    candidates_x = [0]
    candidates_y = [0]
    for box in boxes:
        candidates_x += [box["x"], box["x"] + box["w"], box["x"] - width, box["x"] + box["w"] - width]
        candidates_y += [box["y"], box["y"] + box["h"], box["y"] - height, box["y"] + box["h"] - height]
    best_x = cx
    best_dx = threshold + 1
    for value in candidates_x:
        dx = abs(value - cx)
        if dx < best_dx:
            best_dx = dx
            best_x = value
    best_y = cy
    best_dy = threshold + 1
    for value in candidates_y:
        # Candidates are the origin and edges of the other monitors.
        dy = abs(value - cy)
        if dy < best_dy:
            best_dy = dy
            best_y = value
    return int(best_x), int(best_y)


def arrange_extend(layout, monitors):
    """Arrange enabled outputs: external monitors left->right, internal monitors to their right."""
    external = []
    internal = []
    for monitor in sorted(monitors, key=lambda m: m["name"]):
        name = monitor["name"]
        spec = layout.get(name)
        if not spec or not spec.get("enabled", True) or spec.get("mirror"):
            continue
        if monitor.get("is_internal_default"):
            internal.append((monitor, spec))
        else:
            external.append((monitor, spec))
    ordered = external + internal
    x = 0
    for monitor, spec in ordered:
        width, _ = logical_size(monitor, spec)
        spec["x"] = x
        spec["y"] = 0
        x += width
    return layout


def arrange_mirror(layout, monitors):
    """Mirror every enabled output onto the primary (external first, else internal)."""
    enabled = []
    for monitor in sorted(monitors, key=lambda m: m["name"]):
        spec = layout.get(monitor["name"])
        if spec and spec.get("enabled", True):
            enabled.append((monitor, spec))
    if not enabled:
        raise Problem("没有启用的显示器，无法建立镜像布局")
    external = [(m, s) for m, s in enabled if not m.get("is_internal_default")]
    primary = (external or enabled)[0][0]["name"]
    for monitor, spec in enabled:
        name = monitor["name"]
        if name == primary:
            spec["mirror"] = None
            spec["x"] = 0
            spec["y"] = 0
        else:
            spec["mirror"] = primary
    return layout


def primary_output(layout, monitors):
    candidates = []
    for monitor in monitors:
        spec = layout.get(monitor["name"])
        if not spec or not spec.get("enabled", True) or spec.get("mirror"):
            continue
        candidates.append((int(spec.get("y", 0)), int(spec.get("x", 0)), monitor["name"]))
    if not candidates:
        return None
    candidates.sort()
    return candidates[0][2]


def validate_layout(layout, monitors, *, allow_overlap=False):
    """Validate and normalize a complete layout for all connected monitors."""
    if not isinstance(layout, dict):
        raise Problem("布局必须是对象：{输出名: 参数}")
    by_name = {m["name"]: m for m in monitors}
    if not by_name:
        raise Problem("没有已连接的显示器")
    missing = [name for name in by_name if name not in layout]
    if missing:
        raise Problem(f"布局缺少已连接输出：{', '.join(missing)}")
    unknown = [name for name in layout if name not in by_name]
    if unknown:
        raise Problem(f"布局包含未连接输出：{', '.join(unknown)}")
    normalized = {}
    warnings = []
    enabled_count = 0
    for name, monitor in by_name.items():
        raw = layout[name]
        if not isinstance(raw, dict):
            raise Problem(f"输出 {name} 的参数必须是对象")
        enabled = bool(raw.get("enabled", True))
        mode = validate_mode(monitor, raw.get("mode", "preferred"))
        try:
            scale = float(raw.get("scale", monitor.get("scale", 1.0) or 1.0))
        except (TypeError, ValueError) as error:
            raise Problem(f"{name} 缩放无效：{raw.get('scale')!r}") from error
        if not math.isfinite(scale) or scale < 0.5 or scale > 4:
            raise Problem(f"{name} 缩放必须在 0.5 到 4 之间：{raw.get('scale')!r}")
        try:
            transform = int(raw.get("transform", 0) or 0)
        except (TypeError, ValueError) as error:
            raise Problem(f"{name} 旋转值无效：{raw.get('transform')!r}") from error
        if transform < 0 or transform > 7:
            raise Problem(f"{name} 旋转值必须是 0..7：{transform}")
        try:
            x, y = int(raw.get("x", 0) or 0), int(raw.get("y", 0) or 0)
        except (TypeError, ValueError) as error:
            raise Problem(f"{name} 坐标无效：{raw.get('x')!r}, {raw.get('y')!r}") from error
        if abs(x) > 32768 or abs(y) > 32768:
            raise Problem(f"{name} 坐标超出合理范围：({x}, {y})")
        mirror = raw.get("mirror") or None
        if mirror in ("", "none", "None"):
            mirror = None
        if mirror is not None:
            if not isinstance(mirror, str) or mirror not in by_name:
                raise Problem(f"{name} 镜像目标无效：{mirror!r}")
            if mirror == name:
                raise Problem(f"{name} 不能镜像自己")
        spec = {
            "enabled": enabled,
            "mode": mode,
            "scale": round(scale, 4),
            "transform": transform,
            "x": x,
            "y": y,
            "vrr": bool(raw.get("vrr", False)),
            "mirror": mirror,
        }
        normalized[name] = spec
        if enabled:
            enabled_count += 1
    if enabled_count == 0:
        raise Problem("至少需要启用一块显示器，拒绝关闭全部屏幕")
    for name, spec in normalized.items():
        if not spec["enabled"] and spec["mirror"]:
            spec["mirror"] = None
        if spec["enabled"] and spec["mirror"]:
            target = normalized.get(spec["mirror"])
            if target is None or not target["enabled"]:
                raise Problem(f"{name} 镜像的 {spec['mirror']} 未启用")
            if target.get("mirror"):
                raise Problem(f"{name} 的镜像目标 {spec['mirror']} 自己也在镜像，禁止链式镜像")
    overlaps = find_overlaps(normalized, monitors)
    if overlaps:
        text = "、".join(f"{a}↔{b}" for a, b in overlaps)
        if allow_overlap:
            warnings.append(f"显示器位置重叠：{text}")
        else:
            raise Problem(f"显示器位置重叠（允许重叠请显式 allow_overlap）：{text}")
    return normalized, warnings
