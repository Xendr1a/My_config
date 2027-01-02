"""Hotplug Monitor: Hyprland socket2 event listener (debounced) + low-frequency fallback."""
import json
import os
import select
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import backend
import config
import profiles
import rollback
from config import Problem
from log import make_logger, notify


def external_set(monitors):
    return sorted(m["name"] for m in monitors if not m.get("is_internal"))


def read_state():
    data = config.read_json(config.hotplug_state_file(), default=None)
    return data if isinstance(data, dict) else None


def parse_event(line):
    """Parse a socket2 event line into {'event': ..., 'data': ...}."""
    text = line.strip()
    if ">>" not in text:
        return None
    event, _, data = text.partition(">>")
    event = event.strip()
    data = data.strip()
    if event not in ("monitoradded", "monitoraddedv2", "monitorremoved", "monitorremovedv2",
                     "configreloaded", "monitorchanged"):
        return None
    name = None
    if event.startswith("monitoradded") or event.startswith("monitorremoved"):
        parts = [part.strip() for part in data.split(",")]
        if event.endswith("v2") and len(parts) >= 2:
            name = parts[1]
        elif parts:
            name = parts[0]
    return {"event": event, "name": name, "data": data}


def _profile_for_policy(store, monitors, connected_external):
    hotplug = store.get("hotplug") or {}
    key = "on_external_connected" if connected_external else "on_external_disconnected"
    name = hotplug.get(key)
    if name and name in store["profiles"]:
        available, _ = profiles.profile_available(name, store, monitors)
        if available:
            return name
    # Fallback to the first available matching role/profile.
    if connected_external:
        for candidate in ("extend", "external"):
            if candidate in store["profiles"] and profiles.profile_available(candidate, store, monitors)[0]:
                return candidate
    else:
        for name in profiles.profiles_order(store):
            if store["profiles"][name].get("kind") == "internal-only" \
                    and profiles.profile_available(name, store, monitors)[0]:
                return name
    return None


def _recent_manual_apply(window=3.0, current_external=None):
    marker = config.read_json(config.apply_marker_file(), default=None)
    if not isinstance(marker, dict):
        return False
    if marker.get("source") == "daemon":
        return False
    if current_external is not None and marker.get("external_set") != sorted(current_external):
        return False
    try:
        return time.time() - float(marker.get("time", 0)) < window
    except (TypeError, ValueError):
        return False


def reconcile(store=None, *, monitors=None, reason="event", force=False, dry_run=False, log=None):
    log = log or make_logger(quiet=True)
    if store is None:
        store, monitors = profiles.load(create=True)
    monitors = profiles.annotate_monitors(store, monitors)
    if not monitors:
        return {"action": "noop", "reason": "no monitors"}
    if not (store.get("hotplug") or {}).get("enabled", True) and reason not in ("configreloaded",):
        return {"action": "noop", "reason": "hotplug disabled"}
    current = external_set(monitors)
    stored = read_state()
    if not force and stored is not None and stored.get("external_set") == current:
        if reason == "configreloaded":
            active = store.get("active") or profiles.detect_active(store, monitors)
            if active and active in store["profiles"]:
                try:
                    result = profiles.apply_profile(active, store, monitors, persist=False, log=log)
                    log(f"配置重载后恢复当前方案：{active}")
                    return {"action": "reapplied", "external_set": current, "profile": active,
                            "changed": result["changed"]}
                except Problem as error:
                    log(f"配置重载后恢复方案 {active} 失败：{error}")
        return {"action": "noop", "external_set": current, "profile": stored.get("profile"),
                "reason": "外接屏集合未变化，保留当前布局"}
    target = None
    use_active = reason == "startup" or (reason in ("once", "recover") and force)
    if use_active and store.get("active") in store["profiles"]:
        active = store["active"]
        if profiles.profile_available(active, store, monitors)[0]:
            target = active
    if not target:
        target = _profile_for_policy(store, monitors, bool(current))
    if not target:
        log(f"热插拔：外接屏 {current or '无'}，但没有可用方案")
        return {"action": "noop", "external_set": current, "reason": "no usable profile"}
    log(f"热插拔：{reason} 外接屏 {current or '无'} → 应用方案 {target}")
    if dry_run:
        return {"action": "dry-run", "external_set": current, "profile": target}
    try:
        result = profiles.apply_profile(target, store, monitors, persist=True, log=log, source="daemon")
    except Problem as error:
        log(f"热插拔应用方案 {target} 失败：{error}")
        notify("Displays", f"切换方案 {target} 失败：{error}")
        return {"action": "failed", "external_set": current, "profile": target, "error": str(error)}
    notify("Displays", f"{result['label']} ({len(current)} 外接屏)")
    return {"action": "applied", "external_set": current, "profile": target,
            "changed": result["changed"], "label": result["label"]}


def normalize_boot_workspace(log=None):
    """Give workspace 1 to the enabled external (or built-in) output at boot without stealing focus later."""
    log = log or make_logger(quiet=True)
    try:
        clients = json.loads(backend.hyprctl("clients", "-j").stdout or "[]")
    except (Problem, ValueError):
        return {"action": "skip", "reason": "clients unavailable"}
    if isinstance(clients, list) and clients:
        return {"action": "skip", "reason": "windows already open"}
    try:
        store, monitors = profiles.load(create=True)
        monitors = profiles.annotate_monitors(store, monitors)
    except Problem:
        return {"action": "skip", "reason": "monitors unavailable"}
    enabled = [m for m in monitors if not m.get("disabled") and m.get("width", 0) > 0]
    if not enabled:
        return {"action": "skip", "reason": "no enabled output"}
    external = [m for m in enabled if not m.get("is_internal_default")]
    target = (external or enabled)[0]
    name = target["name"]
    if not backend.PORT_RE.match(str(name)):
        return {"action": "skip", "reason": "invalid output name"}
    try:
        workspaces = json.loads(backend.hyprctl("workspaces", "-j").stdout or "[]")
    except (Problem, ValueError):
        workspaces = []
    ws1 = next((w for w in workspaces if isinstance(w, dict) and w.get("id") == 1), None)
    ws1_monitor = ws1.get("monitor") if isinstance(ws1, dict) else None
    try:
        if ws1_monitor and ws1_monitor != name:
            backend.hyprctl("eval", 'hl.dispatch(hl.dsp.workspace.move({ workspace = "1", monitor = '
                            + json.dumps(name) + ' }))')
        backend.hyprctl("eval", "hl.dispatch(hl.dsp.focus({ workspace = 1 }))")
    except Problem as error:
        log(f"开机 workspace 归一化失败：{error}")
        return {"action": "failed", "error": str(error)}
    log(f"开机 workspace 归一化：workspace 1 → {name}")
    return {"action": "normalized", "monitor": name}


def lid_action(action, store=None, *, log=None):
    log = log or make_logger(quiet=True)
    if store is None:
        store, monitors = profiles.load(create=True)
    else:
        monitors = profiles.annotate_monitors(store)
    if action not in ("close", "open"):
        raise Problem("lid 动作必须是 close 或 open")
    external = external_set(monitors)
    if action == "close":
        if not external:
            log("合盖：没有外接屏，交给 logind 处理")
            return {"action": "noop", "reason": "no external display"}
        active = profiles.detect_active(store, monitors) or store.get("active")
        config.write_json(config.lid_state_file(), {"previous": active, "at": time.strftime("%FT%T")}, backup=False)
        target = None
        for name, spec in store["profiles"].items():
            if spec.get("kind") == "external-only" and profiles.profile_available(name, store, monitors)[0]:
                target = name
                break
        if not target:
            raise Problem("没有可用的仅外接屏方案，无法合盖切换")
        result = profiles.apply_profile(target, store, monitors, persist=True, log=log, source="daemon")
        notify("Displays", f"Lid closed: {result['label']}")
        return {"action": "applied", "profile": target, "previous": active, "changed": result["changed"]}
    saved = config.read_json(config.lid_state_file(), default=None)
    if not isinstance(saved, dict) or not saved.get("previous"):
        return {"action": "noop", "reason": "no saved pre-lid layout"}
    previous = saved.get("previous")
    target = None
    if previous in store["profiles"] and profiles.profile_available(previous, store, monitors)[0]:
        target = previous
    else:
        for name in profiles.profiles_order(store):
            if store["profiles"][name].get("kind") == "internal-only" \
                    and profiles.profile_available(name, store, monitors)[0]:
                target = name
                break
    config.lid_state_file().unlink(missing_ok=True)
    if not target:
        return {"action": "noop", "reason": "no saved profile available"}
    result = profiles.apply_profile(target, store, monitors, persist=True, log=log, source="manual")
    notify("Displays", f"Lid opened: {result['label']}")
    return {"action": "applied", "profile": target, "previous_user_profile": previous, "changed": result["changed"]}


def daemon_status():
    pid = None
    data = config.read_json(config.daemon_pid_file(), default=None)
    if isinstance(data, dict):
        pid = data.get("pid")
    running = config.daemon_running()
    socket_path = backend.find_socket2()
    return {"running": running, "pid": pid if running else None, "socket2": socket_path}


def _spawn_detached(log):
    log_path = open(os.devnull, "w")
    try:
        cli = rollback.cli_path()
        proc = subprocess.Popen(
            [sys.executable, "-B", cli, "daemon"],
            stdin=subprocess.DEVNULL, stdout=log_path, stderr=log_path,
            start_new_session=True, env=dict(os.environ), close_fds=True,
        )
        return proc.pid
    finally:
        log_path.close()


def ensure_daemon(log=None):
    log = log or make_logger(quiet=True)
    if config.daemon_running():
        return {"action": "running", "pid": daemon_status().get("pid")}
    if not backend.find_socket2():
        log("找不到 Hyprland socket2，不启动守护")
        return {"action": "no-hyprland"}
    pid = _spawn_detached(log)
    return {"action": "started", "pid": pid}


def stop_daemon(log=None):
    log = log or make_logger(quiet=True)
    data = config.read_json(config.daemon_pid_file(), default=None)
    pid = data.get("pid") if isinstance(data, dict) else None
    if not isinstance(pid, int) or pid <= 0:
        return {"action": "not-running"}
    try:
        cmdline = Path(f"/proc/{pid}/cmdline").read_bytes().decode("utf-8", "replace")
    except OSError:
        return {"action": "not-running"}
    if "mycfg-display" not in cmdline or "daemon" not in cmdline:
        return {"action": "not-running"}
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError as error:
        raise Problem(f"无法停止守护进程 {pid}：{error}") from error
    for _ in range(60):
        if not config.daemon_running() and not Path(f"/proc/{pid}").exists():
            return {"action": "stopped", "pid": pid}
        time.sleep(0.1)
    if not config.daemon_running():
        return {"action": "stopped", "pid": pid}
    raise Problem(f"守护进程 {pid} 未在 6 秒内退出")


def _connect_socket(path):
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(2.0)
    sock.connect(path)
    sock.setblocking(False)
    return sock


def _read_events(sock, buffer):
    try:
        data = sock.recv(4096)
    except BlockingIOError:
        return buffer, []
    if not data:
        return buffer, None
    buffer += data.decode("utf-8", "replace")
    lines = buffer.split("\n")
    return lines.pop(), lines


def run_daemon(*, once=False, ensure=False, dry_run=False, force=False, log=None):
    global _daemon_stop
    log = log or make_logger()
    if ensure:
        return ensure_daemon(log)
    if once:
        rollback.recover_pending(log=log)
        store, monitors = profiles.load(create=True)
        return reconcile(store, monitors=monitors, reason="once", force=force, dry_run=dry_run, log=log)
    if not backend.find_socket2() and not dry_run:
        log("找不到 Hyprland socket2（当前不是 Hyprland 会话？），守护退出")
        return {"action": "no-hyprland"}
    acquired = False
    try:
        with config.file_lock(config.daemon_lock_file(), nonblocking=True) as lock_file:
            acquired = True
            lock_file.seek(0)
            lock_file.truncate()
            lock_file.write(str(os.getpid()) + "\n")
            lock_file.flush()
            config.write_json(config.daemon_pid_file(), {"pid": os.getpid(), "started": time.strftime("%FT%T")},
                              backup=False)
            log("守护启动：Hyprland socket2 monitoradded/removed/configreloaded + 低频兜底")
            rollback.recover_pending(log=log)
            store, monitors = profiles.load(create=True)
            try:
                result = reconcile(store, monitors=monitors, reason="startup", force=True,
                                   dry_run=dry_run, log=log)
                log(f"启动检查：{result.get('action')} {result.get('profile') or ''}")
                if not dry_run and result.get("action") in ("applied", "reapplied", "noop"):
                    normalize_boot_workspace(log)
            except Problem as error:
                log(f"启动应用布局失败：{error}")
            signal.signal(signal.SIGTERM, lambda *_: globals().__setitem__("_daemon_stop", True))
            _daemon_stop = False
            wake_r, wake_w = os.pipe()
            os.set_blocking(wake_r, False)
            os.set_blocking(wake_w, False)
            old_wakeup = signal.set_wakeup_fd(wake_w, warn_on_full_buffer=False)
            while not _daemon_stop:
                if not backend.find_socket2():
                    log("Hyprland socket2 已消失，守护退出")
                    break
                try:
                    sock = _connect_socket(backend.find_socket2())
                except OSError as error:
                    log(f"连接 Hyprland socket2 失败：{error}，2 秒后重试")
                    time.sleep(2)
                    continue
                pending_deadline = None
                pending_reason = None
                hotplug = store.get("hotplug") or {}
                fallback_s = float(hotplug.get("fallback_poll_seconds", 60) or 0)
                debounce_add = max(0.0, float(hotplug.get("debounce_ms", 800)) / 1000.0)
                debounce_remove = max(debounce_add, 1.5)
                fallback_deadline = time.monotonic() + fallback_s if fallback_s > 0 else None
                buf = ""
                try:
                    while not _daemon_stop:
                        now = time.monotonic()
                        deadlines = [d for d in (pending_deadline, fallback_deadline) if d is not None]
                        timeout = max(0.0, min(deadlines) - now) if deadlines else 5.0
                        try:
                            readable, _, _ = select.select([sock, wake_r], [], [], timeout)
                        except (OSError, ValueError):
                            break
                        if wake_r in readable:
                            try:
                                while os.read(wake_r, 4096):
                                    pass
                            except (BlockingIOError, OSError):
                                pass
                            if _daemon_stop:
                                break
                        if sock in readable:
                            buf, lines = _read_events(sock, buf)
                            if lines is None:
                                log("Hyprland socket2 断开（会话重启？），守护退出")
                                return {"action": "disconnected"}
                            for line in lines:
                                parsed = parse_event(line)
                                if not parsed:
                                    continue
                                event = parsed["event"]
                                if event.startswith("monitorremoved"):
                                    delay = debounce_remove
                                elif event.startswith("monitoradded"):
                                    delay = debounce_add
                                elif event in ("configreloaded", "monitorchanged"):
                                    delay = max(debounce_add, 0.4)
                                else:
                                    delay = debounce_add
                                deadline = time.monotonic() + delay
                                pending_deadline = deadline if pending_deadline is None else max(pending_deadline, deadline)
                                pending_reason = event
                        now = time.monotonic()
                        if pending_deadline is not None and now >= pending_deadline:
                            reason = pending_reason or "event"
                            pending_deadline = None
                            pending_reason = None
                            current_external = None
                            if reason != "configreloaded":
                                try:
                                    _store_now, _monitors_now = profiles.load(create=True)
                                    current_external = external_set(
                                        profiles.annotate_monitors(_store_now, _monitors_now))
                                except Problem:
                                    current_external = None
                            if reason != "configreloaded" and _recent_manual_apply(current_external=current_external):
                                log("忽略自身/手动应用产生的热插拔事件")
                            else:
                                try:
                                    store, monitors = profiles.load(create=True)
                                    result = reconcile(store, monitors=monitors, reason=reason, dry_run=dry_run, log=log)
                                    if result.get("action") not in ("noop", "dry-run"):
                                        log(f"事件 {reason} 处理：{result.get('action')} {result.get('profile') or ''}")
                                except Problem as error:
                                    log(f"热插拔处理失败：{error}")
                            if fallback_s > 0:
                                fallback_deadline = time.monotonic() + fallback_s
                        if fallback_deadline is not None and now >= fallback_deadline:
                            fallback_deadline = time.monotonic() + fallback_s
                            try:
                                store, monitors = profiles.load(create=True)
                                result = reconcile(store, monitors=monitors, reason="fallback", dry_run=dry_run, log=log)
                                if result.get("action") not in ("noop", "dry-run"):
                                    log(f"兜底检查处理：{result.get('action')} {result.get('profile') or ''}")
                            except Problem as error:
                                log(f"兜底检查失败：{error}")
                finally:
                    try:
                        sock.close()
                    except OSError:
                        pass
                try:
                    signal.set_wakeup_fd(old_wakeup)
                    os.close(wake_r)
                    os.close(wake_w)
                except (OSError, ValueError):
                    pass
                log("热插拔监听循环结束")
                return {"action": "disconnected"}
    except Problem as error:
        if "持锁" in str(error):
            log("已有 mycfg-display 守护在运行，退出")
            return {"action": "already-running"}
        raise
    finally:
        if acquired:
            try:
                config.daemon_pid_file().unlink(missing_ok=True)
            except OSError:
                pass


_daemon_stop = False
