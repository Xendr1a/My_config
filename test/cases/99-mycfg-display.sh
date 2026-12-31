#!/usr/bin/env bash
set -euo pipefail
source "$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)/../lib/base-test.sh"

require_command python3
[[ -x /usr/bin/python3 ]] || fail '系统 python3 可用'

# Static syntax check for every new module (system python has GI for gui.py).
/usr/bin/python3 -B - "$ROOT" <<'PY' || fail 'mycfg-display Python 模块静态语法检查'
import sys
from pathlib import Path
root = Path(sys.argv[1])
files = [root / "local/bin/mycfg-display", root / "local/bin/mycfg-display-gui",
         *sorted((root / "local/lib/mycfg-display").glob("*.py")),
         root / "local/lib/mycfg-desktop/display.py",
         root / "test/lib/fake-hyprctl-display.py"]
for path in files:
    compile(path.read_text(encoding="utf-8"), str(path), "exec")
print(f"compiled {len(files)} files")
PY
pass 'mycfg-display Python 模块静态语法检查'

tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
mkdir -p "$tmp/bin" "$tmp/config/hypr" "$tmp/state" "$tmp/run"
cp "$ROOT/hypr/monitors.lua" "$tmp/config/hypr/monitors.lua"
cp "$ROOT/test/lib/fake-hyprctl-display.py" "$tmp/bin/hyprctl"
chmod +x "$tmp/bin/hyprctl"
REAL_WAYLAND="${WAYLAND_DISPLAY:-}"
REAL_XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-}"
REAL_PATH="$PATH"
export HOME="$tmp/home"
mkdir -p "$HOME"
export XDG_CONFIG_HOME="$tmp/config"
export XDG_STATE_HOME="$tmp/state"
export XDG_DATA_HOME="$tmp/home/.local/share"
export PATH="$tmp/bin:/usr/bin:/bin"
export MYCFG_DISPLAY_FAKE_STATE="$tmp/fake-state.json"
export MYCFG_DISPLAY_NO_NOTIFY=1
export MYCFG_DISPLAY_SOCKET2="$tmp/fake.socket2"
touch "$MYCFG_DISPLAY_SOCKET2"
unset HYPRLAND_INSTANCE_SIGNATURE XDG_RUNTIME_DIR

/usr/bin/python3 -B - "$ROOT" "$tmp" <<'PY' || fail 'mycfg-display 核心逻辑、布局、方案、预览回滚、热插拔测试'
import copy
import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

root = Path(sys.argv[1])
tmp = Path(sys.argv[2])
state_path = Path(os.environ["MYCFG_DISPLAY_FAKE_STATE"])
cli = [sys.executable, "-B", str(root / "local/bin/mycfg-display")]

EDP_MODES = ["2560x1600@60.00Hz", "2560x1600@144.00Hz", "2560x1600@240.00Hz"]
HDMI_MODES = ["1920x1080@60.00Hz", "1920x1080@144.00Hz", "1920x1080@200.00Hz", "1280x720@60.00Hz"]


def mon(name, width=0, height=0, refresh=0.0, scale=1.0, x=0, y=0, vrr=False, disabled=False,
        modes=None, transform=0, mirror="none", make="Fake"):
    return {"id": 0, "name": name, "make": make, "model": name, "serial": "", "description": f"{make} {name}",
            "width": width, "height": height, "refreshRate": refresh, "scale": scale, "x": x, "y": y,
            "transform": transform, "vrr": vrr, "disabled": disabled, "mirrorOf": mirror,
            "availableModes": modes or [], "physicalWidth": 500, "physicalHeight": 300,
            "focused": name == "HDMI-A-1", "dpmsStatus": True}


def edp(**kw):
    base = dict(name="eDP-1", width=2560, height=1600, refresh=60.0, scale=1.25, x=0, y=0,
                vrr=True, disabled=False, modes=EDP_MODES)
    base.update(kw)
    return mon(**base)


def hdmi(**kw):
    base = dict(name="HDMI-A-1", width=1920, height=1080, refresh=60.0, scale=1.0, x=2048, y=0,
                vrr=False, disabled=False, modes=HDMI_MODES)
    base.update(kw)
    return mon(**base)


def set_state(monitors, focused="HDMI-A-1"):
    state_path.write_text(json.dumps({"monitors": monitors, "focused": focused}), encoding="utf-8")


def get_state():
    return json.loads(state_path.read_text(encoding="utf-8"))["monitors"]


def by_name():
    return {m["name"]: m for m in get_state()}


def run(*args, expect=0, env=None):
    merged = dict(os.environ)
    if env:
        merged.update(env)
    result = subprocess.run([*cli, *args], capture_output=True, text=True, timeout=30, env=merged)
    assert result.returncode == expect, f"args={args} rc={result.returncode} expect={expect}\nstdout={result.stdout}\nstderr={result.stderr}"
    try:
        payload = json.loads(result.stdout)
    except ValueError as error:
        raise AssertionError(f"non-JSON output for {args}: {result.stdout!r} / {result.stderr!r}") from error
    return payload


# ---- 1. discovery / status / doctor ----
set_state([edp(), hdmi()])
status = run("status")
assert status["ok"] and status["active"] == "custom", status
assert len(status["outputs"]) == 2
h = next(o for o in status["outputs"] if o["name"] == "HDMI-A-1")
assert h["refresh"] == 60.0 and h["scale"] == 1.0 and h["x"] == 2048 and not h["disabled"]
assert len(h["available_modes"]) == 4 and any(m["refresh"] == 200.0 for m in h["available_modes"])
assert h["is_internal"] is False
e = next(o for o in status["outputs"] if o["name"] == "eDP-1")
assert e["is_internal"] is True and e["vrr"] is True and e["scale"] == 1.25
names = {p["name"]: p for p in status["profiles"]}
assert {"laptop", "external", "extend", "mirror", "custom"} <= set(names)
assert all(names[n]["available"] for n in names)
assert status["usable"]
doctor = run("doctor")
assert doctor["ok"], doctor
checks = {c["check"]: c for c in doctor["checks"]}
assert checks["monitors"]["ok"] and checks["socket2"]["ok"] and checks["hypr-monitors-lua"]["ok"]
assert checks["hyprland-configerrors"]["ok"]
print("discovery/status/doctor ok")

# ---- 2. pure layout engine ----
sys.path.insert(0, str(root / "local/lib/mycfg-display"))
import backend
import config
import layout
import profiles
from config import Problem

assert layout.logical_size({"width": 2560, "height": 1600, "scale": 1.25}, {"mode": "preferred", "scale": 1.25, "transform": 0}) == (2048, 1280)
assert layout.logical_size({"width": 2560, "height": 1600, "scale": 1.25}, {"mode": "preferred", "scale": 1.25, "transform": 1}) == (1280, 2048)
assert layout.parse_mode("1920x1080@200")["refresh"] == 200.0
assert layout.parse_mode("preferred")["special"] == "preferred"
assert layout.validate_mode({"name": "HDMI-A-1", "available_modes": [{"width": 1920, "height": 1080, "refresh": 200.0}]}, "1920x1080@200") == "1920x1080@200"
for bad in ("800x600@60", "1920x1080@144", "1920x1080@999"):
    try:
        layout.validate_mode({"name": "HDMI-A-1", "available_modes": [{"width": 1920, "height": 1080, "refresh": 200.0}]}, bad)
    except Problem:
        pass
    else:
        raise AssertionError(f"unsupported mode accepted: {bad}")

monitors = [backend._normalize_monitor(edp()), backend._normalize_monitor(hdmi())]
layout_spec = layout.layout_from_monitors(monitors)
# overlap rejected by default
over = copy.deepcopy(layout_spec); over["HDMI-A-1"]["x"] = 0
try:
    layout.validate_layout(over, monitors)
except Problem as error:
    assert "重叠" in str(error)
else:
    raise AssertionError("overlap accepted")
# allow_overlap returns warning
_, warnings = layout.validate_layout(over, monitors, allow_overlap=True)
assert warnings and "重叠" in warnings[0]
# all disabled rejected
off = copy.deepcopy(layout_spec); off["HDMI-A-1"]["enabled"] = False; off["eDP-1"]["enabled"] = False
try:
    layout.validate_layout(off, monitors)
except Problem as error:
    assert "至少需要启用" in str(error)
else:
    raise AssertionError("all-disabled layout accepted")
# scale bounds
for badscale in (0.4, 4.5, 0):
    bad = copy.deepcopy(layout_spec); bad["HDMI-A-1"]["scale"] = badscale
    try:
        layout.validate_layout(bad, monitors)
    except Problem:
        pass
    else:
        raise AssertionError(f"bad scale accepted: {badscale}")
# snap to edges
snapped = layout.snap_position("HDMI-A-1", 2054, 4, layout_spec, monitors, threshold=16)
assert snapped == (2048, 0), snapped
snapped2 = layout.snap_position("HDMI-A-1", 2050, 300, layout_spec, monitors, threshold=16)
assert snapped2 == (2048, 300), snapped2
# extend arrangement: external left, internal right
arr = copy.deepcopy(layout_spec)
layout.arrange_extend(arr, monitors)
assert arr["HDMI-A-1"]["x"] == 0 and arr["eDP-1"]["x"] == 1920, arr
# mirror arrangement: primary external, internal mirrors
mir = copy.deepcopy(layout_spec)
layout.arrange_mirror(mir, monitors)
assert mir["HDMI-A-1"]["mirror"] is None and mir["eDP-1"]["mirror"] == "HDMI-A-1", mir
# mirror chain rejected
bad = copy.deepcopy(layout_spec)
bad["eDP-1"]["mirror"] = "HDMI-A-1"
bad["HDMI-A-1"]["mirror"] = "eDP-1"
try:
    layout.validate_layout(bad, monitors)
except Problem as error:
    assert "链式" in str(error) or "自己" in str(error) or "镜像" in str(error)
else:
    raise AssertionError("mirror chain accepted")
print("layout engine ok")

# ---- 3. profile resolution / dynamic roles / custom naming ----
store, _ = profiles.load(create=True)
resolved = profiles.resolve_profile("extend", store, monitors)
assert resolved["layout"]["HDMI-A-1"]["x"] == 0 and resolved["layout"]["eDP-1"]["x"] == 1920
resolved_laptop = profiles.resolve_profile("laptop", store, monitors)
assert resolved_laptop["layout"]["eDP-1"]["enabled"] and not resolved_laptop["layout"]["HDMI-A-1"]["enabled"]
resolved_external = profiles.resolve_profile("external", store, monitors)
assert resolved_external["layout"]["HDMI-A-1"]["enabled"] and not resolved_external["layout"]["eDP-1"]["enabled"]
resolved_mirror = profiles.resolve_profile("mirror", store, monitors)
assert resolved_mirror["layout"]["eDP-1"]["mirror"] == "HDMI-A-1"
# custom-named profile with kind internal-only (no hardcoded names in engine)
custom_store = copy.deepcopy(store)
custom_store["profiles"]["inner-only"] = {"label": "Inner only", "description": "test", "kind": "internal-only", "overrides": {}}
res = profiles.resolve_profile("inner-only", custom_store, monitors)
assert res["layout"]["eDP-1"]["enabled"] and not res["layout"]["HDMI-A-1"]["enabled"]

# single-monitor availability
one_mon = [backend._normalize_monitor(edp())]
assert profiles.profile_available("laptop", store, one_mon)[0]
assert not profiles.profile_available("external", store, one_mon)[0]
assert not profiles.profile_available("mirror", store, one_mon)[0]
assert not profiles.profile_available("extend", store, one_mon)[0]

# profile CRUD / import / export / delete (CLI)
saved = run("save", "work", "--label", "Work", "--description", "Saved layout")
assert saved["active"] == "work"
work = run("profiles")
assert any(p["name"] == "work" and p["label"] == "Work" and p["kind"] == "fixed" for p in work["profiles"])
out = run("update", "work", "--label", "Work 2")
assert out["profile"]["label"] == "Work 2"
clone = run("clone", "work", "work-copy", "--label", "Work Copy")
assert clone["name"] == "work-copy"
exp = tmp / "export.json"
run("export", str(exp))
assert exp.exists() and "work" in exp.read_text()
run("delete", "work-copy")
assert not any(p["name"] == "work-copy" for p in run("profiles")["profiles"])
run("delete", "work") if any(p["name"] == "work" for p in run("profiles")["profiles"]) else None
run("import", str(exp), "--merge")
assert any(p["name"] == "work" for p in run("profiles")["profiles"])
# a user profile may be named like a built-in; core dispatches on kind only
store2 = json.loads(Path(config.config_file()).read_text())
store2["profiles"]["my-custom-kind"] = {"label": "Renamed Laptop", "description": "kind test", "kind": "internal-only", "overrides": {}}
Path(config.config_file()).write_text(json.dumps(store2, indent=2))
out = run("apply", "my-custom-kind")
assert out["active"] == "my-custom-kind" and by_name()["HDMI-A-1"]["disabled"] and not by_name()["eDP-1"]["disabled"]
print("profiles ok")

# ---- 4. apply profiles and cycle on fake Hyprland ----
set_state([edp(), hdmi()])
# reset store config to defaults for deterministic built-ins
Path(config.config_file()).unlink()
run("status")
out = run("apply", "laptop")
assert out["active"] == "laptop" and not by_name()["eDP-1"]["disabled"] and by_name()["HDMI-A-1"]["disabled"], out
out = run("apply", "external")
assert out["active"] == "external" and by_name()["eDP-1"]["disabled"] and not by_name()["HDMI-A-1"]["disabled"]
assert by_name()["HDMI-A-1"]["x"] == 0 and by_name()["HDMI-A-1"]["y"] == 0
out = run("apply", "extend")
b = by_name()
assert out["active"] == "extend" and not b["eDP-1"]["disabled"] and not b["HDMI-A-1"]["disabled"]
assert b["HDMI-A-1"]["x"] == 0 and b["eDP-1"]["x"] == 1920, b
out = run("apply", "mirror")
assert out["active"] == "mirror" and by_name()["eDP-1"]["mirrorOf"] == "HDMI-A-1"
# cycle from mirror -> custom (saved current initial layout), then back
cycled = run("cycle")
assert cycled["changed"] and cycled["active"] == "custom", cycled
assert by_name()["eDP-1"]["x"] == 0 and by_name()["HDMI-A-1"]["x"] == 2048
cycled2 = run("cycle")
assert cycled2["active"] == "laptop"
# unsupported layout is rejected before touching live state
bad_layout = json.loads(Path(config.config_file()).read_text())["profiles"]["custom"]["outputs"]
bad_layout = copy.deepcopy(bad_layout)
bad_layout["HDMI-A-1"]["mode"] = "800x600@60"
bad_file = tmp / "bad-layout.json"
bad_file.write_text(json.dumps(bad_layout))
before = get_state()
err = run("apply-layout", str(bad_file), expect=1)
assert "不支持" in err["error"] and get_state() == before
# direct apply-layout with valid layout works
good_layout = {"HDMI-A-1": {"enabled": True, "mode": "1920x1080@200", "scale": 1.0, "transform": 0, "x": 0, "y": 0, "vrr": False, "mirror": None},
               "eDP-1": {"enabled": True, "mode": "2560x1600@60", "scale": 1.25, "transform": 0, "x": 1920, "y": 0, "vrr": True, "mirror": None}}
good_file = tmp / "layout.json"
good_file.write_text(json.dumps(good_layout))
applied = run("apply-layout", str(good_file))
b = by_name()
assert abs(b["HDMI-A-1"]["refreshRate"] - 200.0) < 0.1 and b["eDP-1"]["x"] == 1920
# Noctalia panel sends inline JSON instead of touching a temp file
json_layout = copy.deepcopy(good_layout)
json_layout["HDMI-A-1"]["mode"] = "1920x1080@60"
inline = run("apply-layout", "--json", json.dumps(json_layout))
assert by_name()["HDMI-A-1"]["refreshRate"] == 60.0
assert inline["ok"]
err = run("apply-layout", "--json", "not-json", expect=1)
assert "--json" in err["error"]
run("apply-layout", str(good_file))
print("apply/cycle ok")

# ---- 5. preview / confirm / cancel / timeout rollback / crash recovery ----
# preview + confirm: update custom profile outputs and active
Path(config.config_file()).unlink()
run("status")
# current live layout = extend-ish? fake state is good_layout (HDMI 200 at 0, eDP 1920)
set_state([edp(x=1920), hdmi(x=0, refresh=200.0)])
run("status")  # creates custom from current
new_layout = {"HDMI-A-1": {"enabled": True, "mode": "1920x1080@60", "scale": 1.0, "transform": 0, "x": 0, "y": 0, "vrr": False, "mirror": None},
              "eDP-1": {"enabled": True, "mode": "2560x1600@60", "scale": 1.25, "transform": 0, "x": 1920, "y": 0, "vrr": True, "mirror": None}}
new_file = tmp / "new-layout.json"
new_file.write_text(json.dumps(new_layout))
prev = run("apply-layout", str(new_file), "--preview", "--timeout", "10", "--update-profile", "--commit-profile", "custom")
tok = prev["token"]
assert abs(by_name()["HDMI-A-1"]["refreshRate"] - 60.0) < 0.1
assert run("pending")["pending"]["token"] == tok
assert run("pending")["pending"]["timeout"] == 10
confirmed = run("confirm", tok)
assert confirmed["confirmed"]
store_after = json.loads(Path(config.config_file()).read_text())
assert store_after["active"] == "custom"
assert "1920x1080@60" in store_after["profiles"]["custom"]["outputs"]["HDMI-A-1"]["mode"]
assert abs(by_name()["HDMI-A-1"]["refreshRate"] - 60.0) < 0.1
# watcher exits and pending clears
for _ in range(40):
    if run("pending")["pending"] is None:
        break
    time.sleep(0.25)
assert run("pending")["pending"] is None
# preview timeout auto-rollback (independent watcher)
rollback_layout = copy.deepcopy(new_layout)
rollback_layout["HDMI-A-1"]["mode"] = "1280x720@60"
rf = tmp / "rollback-layout.json"; rf.write_text(json.dumps(rollback_layout))
prev2 = run("apply-layout", str(rf), "--preview", "--timeout", "4")
assert by_name()["HDMI-A-1"]["width"] == 1280
for _ in range(80):
    time.sleep(0.25)
    if by_name()["HDMI-A-1"]["width"] == 1920:
        break
assert by_name()["HDMI-A-1"]["width"] == 1920, "auto rollback did not restore previous layout"
assert by_name()["HDMI-A-1"]["refreshRate"] == 60.0
for _ in range(40):
    if run("pending")["pending"] is None:
        break
    time.sleep(0.25)
# preview cancel rolls back immediately
prev3 = run("apply-layout", str(rf), "--preview", "--timeout", "20")
assert by_name()["HDMI-A-1"]["width"] == 1280
cancelled = run("cancel", prev3["token"])
assert cancelled["cancelled"] and by_name()["HDMI-A-1"]["width"] == 1920
assert run("pending")["pending"] is None
# crash recovery: expired pending with dead watcher restores snapshot
expired = {
    "token": "deadbeef", "created": time.time() - 10, "deadline": time.time() - 1, "timeout": 5,
    "snapshot": {"HDMI-A-1": {"enabled": True, "mode": "1920x1080@60", "scale": 1.0, "transform": 0, "x": 0, "y": 0, "vrr": False, "mirror": None},
                 "eDP-1": {"enabled": True, "mode": "2560x1600@60", "scale": 1.25, "transform": 0, "x": 1920, "y": 0, "vrr": True, "mirror": None}},
    "applied": new_layout, "profile_name": "custom", "commit": {}, "confirmed": False, "rolled_back": False,
    "watcher_pid": 999999, "changes": True,
}
# simulate live state changed to 720 before recovery
set_state([edp(x=1920), hdmi(x=0, width=1280, height=720, refresh=60.0)])
pending_path = tmp / "state/mycfg-display/pending.json"
pending_path.parent.mkdir(parents=True, exist_ok=True)
pending_path.write_text(json.dumps(expired))
out = run("recover")
assert out["status"] == "recovered" and by_name()["HDMI-A-1"]["width"] == 1920
assert not pending_path.exists()
print("preview/rollback ok")

# ---- 6. hotplug policy (--once) and manual apply preservation ----
Path(config.config_file()).unlink()
Path(tmp / "state/mycfg-display/hotplug-state.json").unlink(missing_ok=True)
set_state([edp()])
status = run("status")
out = run("daemon", "--once", "--force")
assert out["action"] == "applied" and out["profile"] == "laptop", out
# external physically appears disabled -> policy on_external_connected=extend
set_state([edp(), hdmi(disabled=True, width=0, height=0, refresh=0.0, x=0, y=0)])
out = run("daemon", "--once")
assert out["action"] == "applied" and out["profile"] == "extend", out
b = by_name()
assert not b["eDP-1"]["disabled"] and not b["HDMI-A-1"]["disabled"]
# manual switch to external is preserved: same external set -> noop
run("apply", "external")
out = run("daemon", "--once")
assert out["action"] == "noop", out
assert by_name()["eDP-1"]["disabled"] and not by_name()["HDMI-A-1"]["disabled"]
# unplug external -> laptop, never black
set_state([edp()])
out = run("daemon", "--once")
assert out["action"] == "applied" and out["profile"] == "laptop", out
assert not by_name()["eDP-1"]["disabled"]
# hotplug disabled setting prevents switching
store_hot = json.loads(Path(config.config_file()).read_text())
store_hot["hotplug"]["enabled"] = False
Path(config.config_file()).write_text(json.dumps(store_hot, indent=2))
set_state([edp(), hdmi()])
out = run("daemon", "--once")
assert out["action"] == "noop" and "disabled" in str(out), out
store_hot["hotplug"]["enabled"] = True
Path(config.config_file()).write_text(json.dumps(store_hot, indent=2))
print("hotplug once ok")

# ---- 7. lid close/open ----
set_state([edp(), hdmi()])
run("apply", "extend")
out = run("lid", "close")
assert out["action"] == "applied" and out["profile"] == "external", out
assert by_name()["eDP-1"]["disabled"] and not by_name()["HDMI-A-1"]["disabled"]
out = run("lid", "open")
assert out["action"] == "applied" and out["profile"] == "extend", out
assert not by_name()["eDP-1"]["disabled"]
print("lid ok")

# ---- 8. socket2 daemon: live event debounce + reconnect on Hyprland restart ----
sock_path = tmp / "run/hypr/fake/.socket2.sock"
sock_path.parent.mkdir(parents=True, exist_ok=True)
sock_path.unlink(missing_ok=True)
server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
server.bind(str(sock_path))
server.listen(2)
server.settimeout(6)
os.environ["MYCFG_DISPLAY_SOCKET2"] = str(sock_path)
# state: start with both connected, active extend
Path(config.config_file()).unlink()
Path(tmp / "state/mycfg-display/hotplug-state.json").unlink(missing_ok=True)
set_state([edp(), hdmi()])
run("status")
daemon_log = tmp / "daemon.log"
env = dict(os.environ)
daemon = subprocess.Popen(cli + ["daemon"], stdout=open(daemon_log, "w"), stderr=subprocess.STDOUT,
                          env=env, start_new_session=True)
conn = None
try:
    conn, _ = server.accept()
    time.sleep(0.8)
    # unplug external in fake state and send monitorremovedv2
    set_state([edp()])
    conn.sendall(b"monitorremovedv2>>0,HDMI-A-1,Fake HDMI-A-1\n")
    for _ in range(80):
        time.sleep(0.25)
        try:
            active_now = json.loads(Path(config.config_file()).read_text()).get("active")
        except Exception:
            active_now = None
        if active_now == "laptop":
            break
    store_now = json.loads(Path(config.config_file()).read_text())
    assert store_now.get("active") == "laptop", store_now.get("active")
    assert "HDMI-A-1" not in by_name()
    # replug external and send monitoraddedv2
    set_state([edp(), hdmi(disabled=True, width=0, height=0, refresh=0.0, x=0, y=0)])
    conn.sendall(b"monitoraddedv2>>0,HDMI-A-1,Fake HDMI-A-1\n")
    for _ in range(80):
        time.sleep(0.25)
        try:
            active_now = json.loads(Path(config.config_file()).read_text()).get("active")
        except Exception:
            active_now = None
        if active_now == "extend" and "HDMI-A-1" in by_name() and not by_name()["HDMI-A-1"]["disabled"]:
            break
    assert not by_name()["HDMI-A-1"]["disabled"]
    assert json.loads(Path(config.config_file()).read_text()).get("active") == "extend"
finally:
    try:
        if conn:
            conn.close()
    except OSError:
        pass
    try:
        server.close()
    except OSError:
        pass
    daemon.terminate()
    try:
        daemon.wait(timeout=3)
    except subprocess.TimeoutExpired:
        daemon.kill()
    sock_path.unlink(missing_ok=True)
assert (tmp / "daemon.log").read_text().strip() != ""
print("socket2 daemon ok")

# ---- 9. hotplug event parser / pure predicate ----
import hotplug
assert hotplug.parse_event("monitoradded>>HDMI-A-1")["name"] == "HDMI-A-1"
assert hotplug.parse_event("monitorremovedv2>>0,eDP-1,desc")["name"] == "eDP-1"
assert hotplug.parse_event("configreloaded>>")["event"] == "configreloaded"
assert hotplug.parse_event("workspace>>1") is None
print("event parser ok")

# ---- 10. boot workspace normalization (no windows -> external workspace 1) ----
state = json.loads(state_path.read_text())
state["monitors"] = [edp(), hdmi()]
state["clients"] = []
state["workspaces"] = [{"id": 1, "monitor": "eDP-1"}]
state["dispatches"] = []
state_path.write_text(json.dumps(state))
out = hotplug.normalize_boot_workspace(log=lambda _m: None)
assert out["action"] == "normalized" and out["monitor"] == "HDMI-A-1", out
state = json.loads(state_path.read_text())
assert any("workspace.move" in item for item in state["dispatches"]), state["dispatches"]
assert any("focus({ workspace = 1 })" in item for item in state["dispatches"]), state["dispatches"]
state["clients"] = [{"title": "already open"}]
state_path.write_text(json.dumps(state))
out = hotplug.normalize_boot_workspace(log=lambda _m: None)
assert out["action"] == "skip" and "windows" in out["reason"], out
print("boot workspace normalization ok")
PY
pass 'mycfg-display 核心逻辑、布局、方案、预览回滚、热插拔测试'

# Optional GUI startup smoke test under a real Wayland session (never changes layout).
if [[ -n "$REAL_WAYLAND" && -n "$REAL_XDG_RUNTIME_DIR" ]] && /usr/bin/python3 -c 'import gi; gi.require_version("Gtk","4.0"); gi.require_version("Adw","1"); from gi.repository import Gtk, Adw' 2>/dev/null; then
  smoke=$(mktemp -d)
  env -u MYCFG_HYPRCTL_BIN -u MYCFG_DISPLAY_FAKE_STATE -u MYCFG_DISPLAY_SOCKET2 \
      WAYLAND_DISPLAY="$REAL_WAYLAND" XDG_RUNTIME_DIR="$REAL_XDG_RUNTIME_DIR" PATH="$REAL_PATH" \
      HOME="$smoke/home" XDG_CONFIG_HOME="$smoke/config" XDG_STATE_HOME="$smoke/state" \
      XDG_DATA_HOME="$smoke/data" MYCFG_DISPLAY_NO_NOTIFY=1 \
      timeout 4 "$ROOT/local/bin/mycfg-display-gui" >"$smoke/gui.log" 2>&1 &
  gui_pid=$!
  sleep 2
  if ! kill -0 "$gui_pid" 2>/dev/null && ! wait "$gui_pid" 2>/dev/null; then
    fail 'mycfg-display-gui 启动冒烟' "$(head -20 "$smoke/gui.log")"
  fi
  wait "$gui_pid" 2>/dev/null || true
  if grep -qiE 'Traceback|Error' "$smoke/gui.log"; then
    fail 'mycfg-display-gui 启动冒烟' "$(head -20 "$smoke/gui.log")"
  fi
  rm -rf "$smoke"
  pass 'mycfg-display-gui 在真实 Wayland 会话启动冒烟（无窗口操作、不改布局）'
else
  skip 'mycfg-display-gui 在真实 Wayland 会话启动冒烟' '无 Wayland 会话或 GI/GTK4/Libadwaita'
fi
