"""Logging and notification helpers for mycfg-display."""
import os
import shutil
import subprocess
import time
from pathlib import Path


def state_dir():
    override = os.environ.get("MYCFG_DISPLAY_STATE_DIR")
    if override:
        return Path(override)
    base = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
    return Path(base) / "mycfg-display"


def log_path():
    return state_dir() / "display.log"


def make_logger(quiet=False, name="mycfg-display"):
    path = log_path()

    def log(message):
        line = f"{time.strftime('%F %T')} {name} {message}"
        if not quiet:
            print(line, file=os.sys.stderr, flush=True)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.exists() and path.stat().st_size > 1024 * 1024:
                path.replace(path.with_suffix(".log.1"))
            with path.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except OSError:
            pass

    return log


def notify(title, message):
    """Best-effort desktop notification; never fails the caller."""
    if os.environ.get("MYCFG_DISPLAY_NO_NOTIFY") == "1":
        return
    if shutil.which("noctalia"):
        try:
            subprocess.run(["noctalia", "msg", "notification-show", str(title), str(message)],
                           capture_output=True, timeout=2, check=False)
            return
        except (OSError, subprocess.TimeoutExpired):
            pass
    if shutil.which("notify-send"):
        try:
            subprocess.run(["notify-send", str(title), str(message)], capture_output=True, timeout=2, check=False)
        except (OSError, subprocess.TimeoutExpired):
            pass
