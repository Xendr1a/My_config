"""Hotplug monitor: udevadm DRM events (primary) + niri ConfigLoaded + slow fallback poll.

niri 26.12's IPC event-stream has no output hotplug event, so the archived
niri-auto-edp approach (udevadm monitor --subsystem-match=drm) is still the
right trigger; the archived 2s polling loop from niri-internal-off is not used
(CPU cost), only a low-frequency configurable fallback (default 60s).
"""
import fcntl
import json
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path

import backend
import profiles
from profiles import Problem

DEFAULT_DEBOUNCE_MS = 800
DEFAULT_FALLBACK_SECONDS = 60
PLUGIN_DIR = "~/.local/share/noctalia/plugins/niri-displays"
NOCTALIA_SETTINGS = "~/.config/noctalia/settings.toml"


def state_dir():
    override = os.environ.get("MYCFG_DISPLAY_STATE_DIR")
    if override:
        return Path(override)
    base = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
    return Path(base) / "mycfg-display"


def state_path():
    return state_dir() / "hotplug-state.json"


def log_path():
    return state_dir() / "display.log"


def make_logger(quiet=False):
    path = log_path()

    def log(message):
        line = f"{time.strftime('%F %T')} {message}"
        if not quiet:
            print(line, file=sys.stderr, flush=True)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.exists() and path.stat().st_size > 1024 * 1024:
                path.replace(path.with_suffix(".log.1"))
            with path.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except OSError:
            pass
    return log


def external_set(outputs, config):
    """Physically connected external outputs (present in niri outputs, even if disabled)."""
    return sorted(item["port"] for item in outputs if not profiles.is_internal(item["port"], config))


def read_state():
    try:
        raw = json.loads(state_path().read_text(encoding="utf-8"))
        if isinstance(raw, dict) and isinstance(raw.get("external_set"), list):
            return raw
    except (OSError, ValueError):
        pass
    return None


def write_state(data):
    path = state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    temp.write_text(json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(temp, path)


def is_hotplug_event(line):
    """udevadm monitor --property emits HOTPLUG=1 for DRM connector changes."""
    return "HOTPLUG=1" in line


def is_niri_event_trigger(line):
    """ConfigLoaded / output config events from `niri msg --json event-stream`."""
    text = line.strip()
    if not text.startswith("{"):
        return False
    for key in ("OutputsChanged", "OutputConfigChanged", "ConfigLoaded"):
        if f'"{key}"' in text:
            return True
    return False


def plugin_installed_and_enabled():
    plugin = Path(os.path.expanduser(PLUGIN_DIR))
    if not plugin.is_dir():
        return False
    settings = Path(os.path.expanduser(NOCTALIA_SETTINGS))
    try:
        text = settings.read_text(encoding="utf-8")
    except OSError:
        return False
    return "xendi/niri-displays" in text or "xendr1a/niri-displays" in text


def reconcile(config, *, force=False, dry_run=False, log=print, layout_arg=None):
    """Apply hotplug policy only when the connected external set changes."""
    outputs = backend.snapshot()
    current = external_set(outputs, config)
    stored = read_state()
    if not force and stored is not None and stored.get("external_set") == current:
        return {"action": "noop", "external_set": current, "profile": stored.get("profile"),
                "reason": "外接屏集合未变化，保留当前布局"}
    hotplug = config.get("hotplug") or {}
    if current:
        target = hotplug.get("on_external_connected", "external")
    else:
        target = hotplug.get("on_external_disconnected", "laptop")
    if target not in (config.get("profiles") or {}):
        raise Problem(f"hotplug 配置指向不存在的布局：{target}")
    log(f"热插拔：外接屏 {current or '无'} → 应用布局 {target}")
    result = profiles.apply_profile(target, config, persist=not dry_run, dry_run=dry_run, log=log, layout=layout_arg)
    if not dry_run:
        write_state({"external_set": current, "profile": target, "updated_at": time.strftime("%FT%T")})
    result = {**result, "action": "applied", "external_set": current, "hotplug_profile": target}
    return result


def _acquire_lock():
    path = state_dir() / "daemon.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(path, "a+", encoding="utf-8")
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    handle.seek(0)
    handle.truncate()
    handle.write(str(os.getpid()) + "\n")
    handle.flush()
    return handle


def _spawn_reader(name, argv, sink, log, stop):
    try:
        proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                text=True, encoding="utf-8", errors="replace", bufsize=1)
    except OSError as error:
        log(f"{name} 启动失败：{error}")
        return None

    def pump():
        try:
            for line in proc.stdout:
                if stop.is_set():
                    break
                sink.put((name, line))
        finally:
            sink.put((name + "-exit", None))

    threading.Thread(target=pump, name=f"reader-{name}", daemon=True).start()
    return proc


def run_daemon(config, *, once=False, dry_run=False, force=False, log=None, ignore_plugin=False):
    log = log or make_logger()
    if once:
        return reconcile(config, force=force, dry_run=dry_run, log=log)
    hotplug = config.get("hotplug") or {}
    if hotplug.get("yield_to_noctalia_plugin", True) and not ignore_plugin and plugin_installed_and_enabled():
        log("检测到已启用的 Noctalia 插件 xendr1a/niri-displays（会同时控制显示器）；守护不启动，避免重复控制。"
            " 停用该插件或加 --ignore-plugin 后再启动 mycfg-display.service")
        return {"action": "yielded", "reason": "niri-displays plugin enabled"}
    if not backend.find_socket():
        log("找不到 Niri IPC socket（当前不是 Niri 会话），守护退出")
        return {"action": "no-niri-session"}
    lock = _acquire_lock()
    if lock is None:
        log("已有 mycfg-display daemon 在运行，退出")
        return {"action": "already-running"}
    try:
        log("守护启动：udevadm DRM 热插拔 + niri 配置事件 + 低频兜底")
        try:
            reconcile(config, force=force, dry_run=dry_run, log=log)
        except Problem as error:
            log(f"启动时应用布局失败：{error}")
        debounce_ms = int(hotplug.get("debounce_ms", DEFAULT_DEBOUNCE_MS))
        fallback_s = float(hotplug.get("fallback_poll_seconds", DEFAULT_FALLBACK_SECONDS))
        debounce_s = max(0.0, debounce_ms / 1000.0)
        sink = queue.Queue()
        stop = threading.Event()
        procs = {}
        udev = _spawn_reader("udev", ["udevadm", "monitor", "--subsystem-match=drm", "--property"], sink, log, stop)
        if udev:
            procs["udev"] = udev
        niri_socket = backend.find_socket()
        niri_proc = _spawn_reader("niri", [backend.niri_binary(), "msg", "--json", "event-stream"],
                                  sink, log, stop) if niri_socket else None
        if niri_proc:
            procs["niri"] = niri_proc
        pending_deadline = None
        fallback_deadline = time.monotonic() + fallback_s if fallback_s > 0 else None
        try:
            while True:
                now = time.monotonic()
                deadlines = [d for d in (pending_deadline, fallback_deadline) if d is not None]
                timeout = max(0.0, min(deadlines) - now) if deadlines else 5.0
                try:
                    source, line = sink.get(timeout=timeout)
                except queue.Empty:
                    source, line = None, None
                now = time.monotonic()
                if source is not None:
                    if source.endswith("-exit"):
                        name = source[:-len("-exit")]
                        log(f"{name} 监视流退出，稍后重连")
                        procs.pop(name, None)
                        if name == "niri" and not backend.find_socket():
                            log("Niri socket 已消失（会话结束），守护退出")
                            break
                        time.sleep(0.5)
                        if name == "udev":
                            proc = _spawn_reader("udev", ["udevadm", "monitor", "--subsystem-match=drm", "--property"], sink, log, stop)
                        else:
                            proc = _spawn_reader("niri", [backend.niri_binary(), "msg", "--json", "event-stream"], sink, log, stop)
                        if proc:
                            procs[name] = proc
                        continue
                    triggered = (is_hotplug_event(line) if source == "udev" else is_niri_event_trigger(line))
                    if triggered:
                        pending_deadline = now + debounce_s
                if pending_deadline is not None and now >= pending_deadline:
                    pending_deadline = None
                    try:
                        result = reconcile(config, force=False, dry_run=dry_run, log=log)
                        if result.get("action") != "noop":
                            log(f"热插拔处理完成：{result.get('hotplug_profile')}")
                    except Problem as error:
                        log(f"热插拔应用失败：{error}")
                    if fallback_s > 0:
                        fallback_deadline = time.monotonic() + fallback_s
                    else:
                        fallback_deadline = None
                if fallback_deadline is not None and time.monotonic() >= fallback_deadline:
                    fallback_deadline = time.monotonic() + fallback_s
                    try:
                        result = reconcile(config, force=False, dry_run=dry_run, log=log)
                        if result.get("action") != "noop":
                            log(f"兜底检查处理完成：{result.get('hotplug_profile')}")
                    except Problem as error:
                        log(f"兜底检查失败：{error}")
        except KeyboardInterrupt:
            log("守护收到中断，退出")
        finally:
            stop.set()
            for proc in procs.values():
                try:
                    proc.terminate()
                    proc.wait(timeout=2)
                except Exception:  # noqa: BLE001
                    try:
                        proc.kill()
                    except Exception:  # noqa: BLE001
                        pass
        return {"action": "stopped"}
    finally:
        lock.close()
