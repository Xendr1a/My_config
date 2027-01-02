"""Rollback Manager: snapshot, independent watcher process, confirm/cancel and crash recovery."""
import os
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path

import backend
import config
import profiles
from config import Problem
from log import make_logger, notify

DEFAULT_TIMEOUT = 20


def cli_path():
    candidate = Path(__file__).resolve().parents[2] / "bin/mycfg-display"
    if candidate.exists():
        return str(candidate)
    found = shutil.which("mycfg-display")
    if found:
        return found
    raise Problem("找不到 mycfg-display 入口，无法启动回滚守护")


def _spawn_watcher(token):
    log = open(os.devnull, "w")
    try:
        proc = subprocess.Popen(
            [sys.executable, "-B", cli_path(), "rollback-watch", "--token", token],
            stdin=subprocess.DEVNULL, stdout=log, stderr=log,
            start_new_session=True, env=dict(os.environ), close_fds=True,
        )
        return proc.pid
    finally:
        log.close()


def _write_pending(data):
    config.write_json(config.pending_file(), data, backup=False)


def read_pending():
    data = config.read_json(config.pending_file(), default=None)
    return data if isinstance(data, dict) else None


def begin_preview(layout_spec, *, profile_name=None, timeout=DEFAULT_TIMEOUT, monitors=None,
                  allow_overlap=False, commit=None, log=None):
    """Apply a layout temporarily, arm an independent auto-rollback watcher and return a token."""
    log = log or make_logger(quiet=True)
    timeout = max(3, int(timeout))
    result = backend.apply_layout(layout_spec, monitors, allow_overlap=allow_overlap, log=log)
    token = secrets.token_hex(8)
    pending = {
        "token": token,
        "created": time.time(),
        "deadline": time.time() + timeout,
        "timeout": timeout,
        "snapshot": result["snapshot"],
        "applied": result["layout"],
        "profile_name": profile_name,
        "commit": commit or ({"set_active": profile_name} if profile_name else {}),
        "confirmed": False,
        "rolled_back": False,
        "watcher_pid": None,
        "changes": result["changed"],
    }
    _write_pending(pending)
    # Mark the resulting external set so the hotplug daemon does not fight a manual preview.
    monitors_after = profiles.annotate_monitors(config.load_store(create=True), result["monitors"])
    profiles.touch_apply_state(config.load_store(create=False), monitors_after, profile_name or "__preview__")
    try:
        pending["watcher_pid"] = _spawn_watcher(token)
        _write_pending(pending)
    except Exception as error:  # noqa: BLE001 - without a watcher, restore immediately
        backend.restore_snapshot(result["snapshot"], log=log)
        config.pending_file().unlink(missing_ok=True)
        raise Problem(f"无法启动自动回滚守护，已恢复原布局：{error}") from error
    return {
        "token": token,
        "deadline": pending["deadline"],
        "timeout": timeout,
        "changed": result["changed"],
        "snapshot": result["snapshot"],
        "layout": result["layout"],
        "outputs": result["monitors"],
        "messages": result.get("warnings", []),
    }


def _commit_store(commit, log=None):
    if not isinstance(commit, dict) or not commit:
        return
    store = config.load_store(create=True)
    action = commit.get("action") or ("set_active" if commit.get("set_active") else None)
    if commit.get("save_profile"):
        action = "save_current"
    if action == "save_current":
        name = commit.get("profile") or commit.get("save_profile")
        profiles.save_current(store, name, monitors=None,
                              label=commit.get("label"), description=commit.get("description"),
                              set_active=commit.get("set_active", True))
        return
    if action == "update_outputs":
        name = commit.get("profile")
        if name not in store["profiles"]:
            raise Problem(f"待更新的方案不存在：{name}")
        monitors = profiles.annotate_monitors(store)
        outputs = layout_from_live(monitors)
        profiles.update_profile(store, name, outputs=outputs,
                                label=commit.get("label"), description=commit.get("description"),
                                set_active=commit.get("set_active", True))
        return
    if action == "set_active":
        name = commit.get("profile") or commit.get("set_active")
        if name and name not in store["profiles"]:
            raise Problem(f"未知布局方案：{name}")
        if name:
            store["active"] = name
            config.save_store(store, backup=True)
        return
    raise Problem(f"未知提交动作：{action!r}")


def layout_from_live(monitors):
    import layout
    return layout.layout_from_monitors(monitors)


def confirm(token, log=None):
    log = log or make_logger(quiet=True)
    pending = read_pending()
    if not pending:
        raise Problem("没有待确认的布局预览")
    if pending.get("token") != token:
        raise Problem("预览令牌不匹配")
    if pending.get("rolled_back"):
        raise Problem("该预览已超时回滚")
    if pending.get("confirmed"):
        return pending
    if time.time() > float(pending.get("deadline", 0)) + 0.25:
        # Watcher may not have run yet; restore now for safety.
        _rollback_pending(pending, reason="timeout", log=log)
        raise Problem("预览已超时并自动回滚")
    try:
        _commit_store(pending.get("commit") or {}, log=log)
    except Exception as error:  # noqa: BLE001 - commit failure must roll back runtime
        log(f"确认时保存配置失败：{error}；立即回滚")
        _rollback_pending(pending, reason=f"commit-failed: {error}", log=log)
        raise Problem(f"保存配置失败，已回滚到原布局：{error}") from error
    pending["confirmed"] = True
    pending["confirmed_at"] = time.time()
    _write_pending(pending)
    store = config.load_store(create=False)
    try:
        monitors_after = profiles.annotate_monitors(store)
        profiles.touch_apply_state(store, monitors_after, pending.get("profile_name") or store.get("active") or "__preview__")
    except Exception:  # noqa: BLE001
        pass
    log("预览已确认，布局已保存")
    notify("Displays", "Layout kept and saved")
    return pending


def _rollback_pending(pending, *, reason="cancelled", log=None):
    log = log or make_logger(quiet=True)
    if pending.get("rolled_back"):
        return
    pending["rolled_back"] = True
    pending["rollback_reason"] = reason
    pending["rolled_back_at"] = time.time()
    _write_pending(pending)
    try:
        backend.restore_snapshot(pending.get("snapshot") or {}, log=log)
        log(f"已回滚布局（{reason}）")
        notify("Displays", "Layout reverted")
    except Exception as error:  # noqa: BLE001
        log(f"回滚失败（{reason}）：{error}")
        pending["rollback_error"] = str(error)
        _write_pending(pending)
    try:
        config.pending_file().unlink(missing_ok=True)
    except OSError:
        pass


def cancel(token, log=None):
    log = log or make_logger(quiet=True)
    pending = read_pending()
    if not pending:
        return {"cancelled": False, "message": "没有待确认的布局预览"}
    if pending.get("token") != token:
        raise Problem("预览令牌不匹配")
    if pending.get("confirmed"):
        raise Problem("预览已确认，无法再回滚")
    _rollback_pending(pending, reason="cancelled", log=log)
    return {"cancelled": True, "token": token}


def pending_status():
    pending = read_pending()
    if not pending:
        return None
    return {
        "token": pending.get("token"),
        "deadline": pending.get("deadline"),
        "timeout": pending.get("timeout"),
        "remaining": max(0.0, float(pending.get("deadline", 0)) - time.time()),
        "confirmed": bool(pending.get("confirmed")),
        "rolled_back": bool(pending.get("rolled_back")),
        "profile_name": pending.get("profile_name"),
        "watcher_pid": pending.get("watcher_pid"),
        "changes": pending.get("changes"),
    }


def _watcher_alive(pid):
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        cmdline = Path(f"/proc/{pid}/cmdline").read_bytes().decode("utf-8", "replace")
    except OSError:
        return False
    return "rollback-watch" in cmdline and str(pid) in cmdline or "mycfg-display" in cmdline


def recover_pending(log=None, spawn=True):
    """Called by CLI/daemon at startup: restore expired previews, or re-arm a dead watcher."""
    log = log or make_logger(quiet=True)
    pending = read_pending()
    if not pending:
        return {"status": "none"}
    if pending.get("rolled_back") or pending.get("confirmed"):
        config.pending_file().unlink(missing_ok=True)
        return {"status": "cleaned", "confirmed": bool(pending.get("confirmed"))}
    if time.time() >= float(pending.get("deadline", 0)):
        _rollback_pending(pending, reason="recovered-expired", log=log)
        return {"status": "recovered"}
    pid = pending.get("watcher_pid")
    if spawn and not _watcher_alive(pid):
        try:
            pending["watcher_pid"] = _spawn_watcher(pending["token"])
            _write_pending(pending)
            log(f"回滚守护已重新启动：pid {pending['watcher_pid']}")
            return {"status": "rearmed", "pid": pending["watcher_pid"]}
        except Exception as error:  # noqa: BLE001
            log(f"重新启动回滚守护失败：{error}")
    return {"status": "pending", "remaining": max(0.0, float(pending.get("deadline", 0)) - time.time())}


def rollback_watch(token, log=None):
    """Foreground watcher process; independent of the panel/CLI process."""
    log = log or make_logger(quiet=True)
    handled = False
    while True:
        pending = read_pending()
        if not pending:
            return 0
        if pending.get("token") != token:
            return 0
        if pending.get("confirmed"):
            config.pending_file().unlink(missing_ok=True)
            log("自动回滚守护退出：已确认")
            return 0
        if pending.get("rolled_back"):
            config.pending_file().unlink(missing_ok=True)
            log("自动回滚守护退出：已回滚")
            return 0
        if time.time() >= float(pending.get("deadline", 0)):
            if not handled:
                _rollback_pending(pending, reason="timeout", log=log)
                handled = True
                return 0
        time.sleep(0.25)
