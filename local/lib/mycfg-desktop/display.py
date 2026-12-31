"""Compatibility layer: mycfg-desktop display-* delegates to the mycfg-display Hyprland engine."""
import sys
from pathlib import Path

from storage import Problem, run

_DISPLAY_LIB = Path(__file__).resolve().parent.parent / "mycfg-display"
if str(_DISPLAY_LIB) not in sys.path:
    sys.path.insert(0, str(_DISPLAY_LIB))

import backend  # noqa: E402
import config  # noqa: E402
import profiles  # noqa: E402
from config import Problem as DisplayProblem  # noqa: E402

IPC_TIMEOUT = 2


def _wrap(callable_):
    """Translate mycfg-display errors into the desktop CLI's Problem type."""
    try:
        return callable_()
    except DisplayProblem as error:
        raise Problem(str(error)) from error


def connected():
    return _wrap(backend.read_monitors)


def usable_profiles(outputs=None):
    store, monitors = _wrap(lambda: profiles.load(create=True, monitors=outputs))
    return tuple(item["name"] for item in profiles.list_profiles(store, monitors)["profiles"] if item["available"])


def detect_active(outputs=None):
    store, monitors = _wrap(lambda: profiles.load(create=True, monitors=outputs))
    return profiles.detect_active(store, monitors)


def open_gui():
    import subprocess
    import shutil
    binary = shutil.which("mycfg-display-gui")
    if not binary:
        fallback = Path(__file__).resolve().parent.parent.parent / "bin/mycfg-display-gui"
        if fallback.exists():
            binary = str(fallback)
    if not binary:
        raise Problem("mycfg-display-gui not installed")
    try:
        subprocess.Popen([binary], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError as error:
        raise Problem(f"Could not open display manager: {error}") from error
    return {"message": "Opened display manager"}


def active_workspace_layout():
    try:
        raw = run("hyprctl", "activeworkspace", "-j", timeout=IPC_TIMEOUT)
    except (Problem, ValueError):
        return None
    import json
    try:
        data = json.loads(raw.stdout)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    tiled = data.get("tiledLayout")
    if not isinstance(tiled, str) or not tiled:
        return None
    return {
        "id": data.get("id"),
        "name": data.get("name"),
        "monitor": data.get("monitor"),
        "layout": tiled,
    }


def format_usable(profile_ids, store=None):
    if store is None:
        store, _ = _wrap(lambda: profiles.load(create=True))
    return [{"name": name, "label": store["profiles"].get(name, {}).get("label", name)} for name in profile_ids]


def status(workspace=None):
    def collect():
        store, monitors = profiles.load(create=True)
        listing = profiles.list_profiles(store, monitors)
        active = listing["active"]
        ws = active_workspace_layout()
        return {
            "outputs": monitors,
            "active": active,
            "active_label": store["profiles"].get(active, {}).get("label") if active else None,
            "usable": [{"name": item["name"], "label": item["label"]} for item in listing["profiles"] if item["available"]],
            "profiles": listing["profiles"],
            "layout": ws["layout"] if ws else None,
            "workspace": ws,
        }
    return _wrap(collect)


def cycle(workspace=None):
    def collect():
        store, monitors = profiles.load(create=True)
        previous = profiles.detect_active(store, monitors)
        result = profiles.cycle_profile(store, monitors, persist=True)
        after = profiles.list_profiles(store, result["outputs"])
        active = result["active"]
        changed = active != previous
        if changed:
            message = f"Switched display profile to {result['label']}"
        else:
            message = f"Only {result['label']} is usable with the connected outputs"
        return {
            "previous": previous,
            "active": active,
            "active_label": result["label"],
            "changed": changed,
            "outputs": result["outputs"],
            "usable": [{"name": item["name"], "label": item["label"]} for item in after["profiles"] if item["available"]],
            "message": message,
        }
    return _wrap(collect)


def switch(workspace, profile):
    def collect():
        store, monitors = profiles.load(create=True)
        if profile not in store["profiles"]:
            raise DisplayProblem(f"Unknown display profile: {profile}")
        available, reason = profiles.profile_available(profile, store, monitors)
        if not available:
            names = ", ".join(item["name"] for item in monitors) or "none"
            raise DisplayProblem(f"Display profile {profile} is not usable with the connected outputs ({names}): {reason}")
        previous = profiles.detect_active(store, monitors)
        result = profiles.apply_profile(profile, store, monitors, persist=True)
        after = profiles.list_profiles(store, result["outputs"])
        active = profiles.detect_active(store, result["outputs"]) or profile
        return {
            "previous": previous,
            "active": active,
            "active_label": result["label"],
            "changed": active != previous,
            "outputs": result["outputs"],
            "usable": [{"name": item["name"], "label": item["label"]} for item in after["profiles"] if item["available"]],
            "message": f"Switched display profile to {result['label']}",
        }
    return _wrap(collect)
