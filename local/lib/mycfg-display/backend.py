"""Niri IPC backend: read outputs, validate requests, send commands, verify results.

Lessons from archived upstream tools:
- niri-internal-off: discover NIRI_SOCKET for systemd services, sysfs as diagnostic.
- niri-auto-edp: DRM hotplug trigger (used by hotplug.py).
- niri 26.12: `niri msg output ...` exits 0 even when the request is ignored
  (last output off, unsupported mode, transform on nested output), so every
  command is verified by re-reading `niri msg --json outputs`.
"""
import glob
import json
import os
import subprocess
import time

INTERNAL_PREFIXES = ("eDP-", "LVDS-", "DSI-")
VALID_TRANSFORMS = ("normal", "90", "180", "270", "flipped", "flipped-90", "flipped-180", "flipped-270")
TRANSFORM_BY_JSON = {
    "Normal": "normal", "normal": "normal",
    "90": "90", "_90": "90",
    "180": "180", "_180": "180",
    "270": "270", "_270": "270",
    "Flipped": "flipped", "flipped": "flipped",
    "Flipped90": "flipped-90", "flipped-90": "flipped-90",
    "Flipped180": "flipped-180", "flipped-180": "flipped-180",
    "Flipped270": "flipped-270", "flipped-270": "flipped-270",
}
IPC_TIMEOUT = 5.0


class Problem(Exception):
    pass


def niri_binary():
    return os.environ.get("MYCFG_NIRI_BIN", "niri")


def find_socket():
    """Find the running niri IPC socket (systemd user services may lack NIRI_SOCKET)."""
    env = os.environ.get("NIRI_SOCKET")
    if env and os.path.exists(env):
        return env
    runtime = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    candidates = glob.glob(f"{runtime}/niri.*.sock")
    if not candidates:
        return None
    alive = []
    for path in candidates:
        stem = os.path.basename(path)[:-len(".sock")]
        pid_text = stem.rsplit(".", 1)[-1]
        if pid_text.isdigit():
            try:
                with open(f"/proc/{pid_text}/comm", encoding="utf-8") as fh:
                    if fh.read().strip() != "niri":
                        continue
            except OSError:
                continue
        alive.append(path)
    pool = alive or candidates
    pool.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    return pool[0]


def _env():
    env = dict(os.environ)
    socket = find_socket()
    if socket:
        env["NIRI_SOCKET"] = socket
    env.setdefault("LC_ALL", "C")
    return env


def run_niri(args, timeout=IPC_TIMEOUT):
    socket = find_socket()
    if not socket:
        raise Problem("找不到 Niri IPC socket（当前不是 Niri 会话？）")
    try:
        result = subprocess.run([niri_binary(), *args], capture_output=True, text=True,
                                encoding="utf-8", errors="replace", timeout=timeout, env=_env())
    except OSError as error:
        raise Problem(f"无法执行 niri：{error}") from error
    except subprocess.TimeoutExpired as error:
        raise Problem(f"niri {' '.join(args)} 超时") from error
    return result


def _msg(*args):
    result = run_niri(["msg", *args])
    if result.returncode != 0:
        message = result.stderr.strip() or result.stdout.strip() or f"退出码 {result.returncode}"
        raise Problem(f"niri msg {' '.join(args)} 失败：{message}")
    return result


def version():
    result = run_niri(["--version"])
    if result.returncode != 0:
        raise Problem(f"niri --version 失败：{result.stderr.strip()}")
    return result.stdout.strip()


def normalize_transform(value):
    if value is None:
        return "normal"
    text = str(value)
    if text in TRANSFORM_BY_JSON:
        return TRANSFORM_BY_JSON[text]
    low = text.lower()
    if low in TRANSFORM_BY_JSON:
        return TRANSFORM_BY_JSON[low]
    raise Problem(f"无法识别的输出旋转值：{value!r}")


def format_scale(value):
    text = f"{float(value):.4f}"
    text = text.rstrip("0").rstrip(".")
    return text or "0"


def format_mode(width, height, refresh_mhz):
    return f"{int(width)}x{int(height)}@{float(refresh_mhz) / 1000.0:.3f}"


def logical_size(width, height, scale, transform):
    """Fallback logical size; prefer live niri logical.width/height when available."""
    if scale <= 0:
        scale = 1.0
    w = int(width / scale)
    h = int(height / scale)
    if transform in ("90", "270", "flipped-90", "flipped-270"):
        w, h = h, w
    return w, h


def parse_outputs(raw, focused=None):
    if not isinstance(raw, dict):
        raise Problem("niri 返回的输出列表不是 JSON 对象")
    outputs = []
    for port, info in raw.items():
        if not isinstance(info, dict):
            raise Problem(f"niri 返回的输出条目无效：{port}")
        modes = []
        for mode in info.get("modes") or []:
            if not isinstance(mode, dict):
                continue
            try:
                modes.append({
                    "width": int(mode.get("width", 0)),
                    "height": int(mode.get("height", 0)),
                    "refresh": round(float(mode.get("refresh_rate", 0)) / 1000.0, 3),
                    "refresh_mhz": int(mode.get("refresh_rate", 0)),
                    "preferred": bool(mode.get("is_preferred", False)),
                })
            except (TypeError, ValueError):
                continue
        current = None
        index = info.get("current_mode")
        if isinstance(index, int) and 0 <= index < len(modes):
            current = modes[index]
        logical = info.get("logical")
        enabled = isinstance(logical, dict) and current is not None and int(logical.get("width", 0)) > 0
        logical_info = None
        if enabled:
            logical_info = {
                "x": int(round(float(logical.get("x", 0)))),
                "y": int(round(float(logical.get("y", 0)))),
                "width": int(logical.get("width", 0)),
                "height": int(logical.get("height", 0)),
                "scale": float(logical.get("scale", 1.0)),
                "transform": normalize_transform(logical.get("transform", "normal")),
            }
        make = str(info.get("make") or "").strip()
        model = str(info.get("model") or "").strip()
        label = " ".join(part for part in (make, model) if part) or port
        entry = {
            "port": port,
            "name": label,
            "make": make,
            "model": model,
            "serial": info.get("serial"),
            "enabled": enabled,
            "current_mode": current,
            "width": current["width"] if current else 0,
            "height": current["height"] if current else 0,
            "refresh": current["refresh"] if current else 0.0,
            "modes": modes,
            "vrr_supported": bool(info.get("vrr_supported", False)),
            "vrr_enabled": bool(info.get("vrr_enabled", False)),
            "logical": logical_info,
            "x": logical_info["x"] if logical_info else 0,
            "y": logical_info["y"] if logical_info else 0,
            "logical_width": logical_info["width"] if logical_info else 0,
            "logical_height": logical_info["height"] if logical_info else 0,
            "scale": logical_info["scale"] if logical_info else 1.0,
            "transform": logical_info["transform"] if logical_info else "normal",
            "focused": port == focused,
            "is_internal": port.startswith(INTERNAL_PREFIXES),
        }
        outputs.append(entry)
    outputs.sort(key=lambda item: item["port"])
    return outputs


def snapshot():
    """Read outputs + focused output through one niri IPC session."""
    raw_result = _msg("--json", "outputs")
    try:
        raw = json.loads(raw_result.stdout)
    except (ValueError, TypeError) as error:
        raise Problem("无法解析 niri msg --json outputs") from error
    focused = None
    try:
        focused_result = _msg("--json", "focused-output")
        focused_raw = json.loads(focused_result.stdout)
        if isinstance(focused_raw, dict) and isinstance(focused_raw.get("name"), str):
            focused = focused_raw["name"]
    except Problem:
        pass
    return parse_outputs(raw, focused)


def by_port(outputs):
    return {item["port"]: item for item in outputs}


def enabled_ports(outputs):
    return [item["port"] for item in outputs if item["enabled"]]


# ---- validation helpers (pure, unit-tested) ----

def parse_mode_request(text):
    """'1920x1080' or '1920x1080@240' -> (width, height, refresh_hz|None)."""
    if not isinstance(text, str) or not text.strip():
        raise Problem("模式不能为空")
    body = text.strip()
    if body == "auto":
        return "auto"
    refresh = None
    if "@" in body:
        size, _, rate = body.partition("@")
        try:
            refresh = float(rate)
        except ValueError as error:
            raise Problem(f"模式刷新率无法解析：{text}") from error
    else:
        size = body
    try:
        width, height = (int(part) for part in size.lower().split("x", 1))
    except (ValueError, TypeError) as error:
        raise Problem(f"模式写法应为 宽x高@刷新率，例如 1920x1080@60：{text}") from error
    if width <= 0 or height <= 0:
        raise Problem(f"模式尺寸无效：{text}")
    if refresh is not None and refresh <= 0:
        raise Problem(f"模式刷新率无效：{text}")
    return (width, height, refresh)


def match_mode(output, request):
    """Resolve a mode request against the output's advertised modes.

    Returns None for "auto", otherwise the canonical string to hand to niri.
    Rejects unsupported combinations instead of letting niri silently ignore them.
    """
    parsed = parse_mode_request(request)
    if parsed == "auto":
        return None
    width, height, refresh = parsed
    candidates = [m for m in output["modes"] if m["width"] == width and m["height"] == height]
    if not candidates:
        available = ", ".join(sorted({f"{m['width']}x{m['height']}" for m in output["modes"]})) or "无"
        raise Problem(f"{output['port']} 不支持分辨率 {width}x{height}；可用：{available}")
    if refresh is None:
        best = max(candidates, key=lambda m: m["refresh"])
        return format_mode(best["width"], best["height"], best["refresh_mhz"])
    matched = [m for m in candidates if abs(m["refresh"] - refresh) < 0.5]
    if not matched:
        rates = ", ".join(f"{m['refresh']:g}" for m in sorted(candidates, key=lambda m: m["refresh"]))
        raise Problem(f"{output['port']} 在 {width}x{height} 下不支持 {refresh:g}Hz；可用：{rates}")
    best = min(matched, key=lambda m: abs(m["refresh"] - refresh))
    return format_mode(best["width"], best["height"], best["refresh_mhz"])


def validate_scale(value):
    try:
        scale = float(value)
    except (TypeError, ValueError) as error:
        raise Problem(f"缩放无法解析：{value!r}") from error
    if scale != scale or scale in (float("inf"), float("-inf")):
        raise Problem(f"缩放无效：{value!r}")
    if scale < 1:
        raise Problem("缩放低于 1 会让 Electron/QQ 等客户端按错误尺寸渲染（见 niri-display-layout），本工具只允许 >= 1")
    if scale > 4:
        raise Problem("缩放超过 4 不合理；请检查输入")
    return round(scale, 4)


def validate_transform(value):
    if value not in VALID_TRANSFORMS:
        raise Problem(f"旋转值无效：{value!r}；可用：{', '.join(VALID_TRANSFORMS)}")
    return value


def validate_position(x, y):
    try:
        ix, iy = int(x), int(y)
    except (TypeError, ValueError) as error:
        raise Problem(f"位置无法解析：{x},{y}") from error
    if abs(ix) > 32768 or abs(iy) > 32768:
        raise Problem("位置超出合理范围")
    return ix, iy


# ---- runtime commands ----

def enable(port):
    _msg("output", port, "on")


def disable(port):
    _msg("output", port, "off")


def set_mode(port, mode_string):
    _msg("output", port, "mode", mode_string)


def set_scale(port, scale):
    _msg("output", port, "scale", format_scale(scale))


def set_transform(port, transform):
    _msg("output", port, "transform", transform)


def set_position(port, x, y):
    _msg("output", port, "position", "set", "--", str(int(x)), str(int(y)))


def set_vrr(port, on):
    _msg("output", port, "vrr", "on" if on else "off")


def focus(port):
    _msg("action", "focus-monitor", port)


def wait_for(port, want_enabled, timeout=2.5, interval=0.1):
    """Poll briefly until the output reaches the requested enabled state."""
    deadline = time.monotonic() + timeout
    while True:
        outputs = by_port(snapshot())
        item = outputs.get(port)
        if item is not None and item["enabled"] == want_enabled:
            return item
        if time.monotonic() >= deadline:
            if item is None:
                raise Problem(f"输出 {port} 已不在 niri 输出列表中")
            state = "启用" if want_enabled else "关闭"
            raise Problem(f"{port} 未能{state}（niri 未报错但状态未改变）")
        time.sleep(interval)
