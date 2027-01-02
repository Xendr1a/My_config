#!/usr/bin/env python3
"""A private fake Hyprland/D-Bus/pacman/Noctalia environment for CLI tests."""
import json
import os
from pathlib import Path
import re
import sys
import tomllib

sys.dont_write_bytecode = True
fixture = Path(os.environ["MYCFG_DESKTOP_FIXTURE"])
name = Path(sys.argv[0]).name
args = sys.argv[1:]

with (fixture / "commands").open("a") as stream:
    print(name, *args, file=stream)


def apply_hypr_profile(monitors, profile):
    by_name = {item["name"]: item for item in monitors}
    if profile == "mobile":
        if "eDP-1" in by_name:
            by_name["eDP-1"].update(disabled=False, x=0, y=0, scale=1.25, vrr=True)
    elif profile == "docked-dp1":
        if "DP-1" in by_name:
            by_name["DP-1"].update(disabled=False, x=0, y=0, scale=1.0, vrr=False)
        if "eDP-1" in by_name:
            by_name["eDP-1"].update(disabled=True)
    elif profile == "docked-dp1-dual":
        if "DP-1" in by_name:
            by_name["DP-1"].update(disabled=False, x=0, y=0, scale=1.0, vrr=False)
        if "eDP-1" in by_name:
            by_name["eDP-1"].update(disabled=False, x=2560, y=0, scale=1.25, vrr=True)
    elif profile == "docked-dp2":
        if "DP-2" in by_name:
            by_name["DP-2"].update(disabled=False, x=0, y=0, scale=1.0, vrr=False)
        if "eDP-1" in by_name:
            by_name["eDP-1"].update(disabled=False, x=2560, y=0, scale=1.25, vrr=True)
    elif profile == "docked-dp2-external":
        if "DP-2" in by_name:
            by_name["DP-2"].update(disabled=False, x=0, y=0, scale=1.0, vrr=False)
        if "eDP-1" in by_name:
            by_name["eDP-1"].update(disabled=True)
    else:
        sys.exit(f"unknown profile {profile}")


def detect_hypr_profile(monitors):
    by_name = {item["name"]: item for item in monitors}

    def enabled(key):
        return key in by_name and not by_name[key].get("disabled", False)

    if "DP-1" in by_name:
        return "docked-dp1-dual" if enabled("eDP-1") else "docked-dp1"
    if "DP-2" in by_name:
        return "docked-dp2" if enabled("eDP-1") else "docked-dp2-external"
    return "mobile"


def apply_lua_monitor(monitors, expr):
    match = re.search(r'output\s*=\s*"([^"]+)"', expr)
    if not match:
        sys.exit(f"unexpected hl.monitor output: {expr}")
    name = match.group(1)
    item = next((m for m in monitors if m.get("name") == name), None)
    if item is None:
        item = {"name": name, "width": 0, "height": 0, "refreshRate": 0.0,
                "scale": 1.0, "x": 0, "y": 0, "vrr": False, "disabled": True,
                "transform": 0, "mirrorOf": "none", "availableModes": []}
        monitors.append(item)
    if re.search(r'disabled\s*=\s*true', expr):
        item["disabled"] = True
        return
    item["disabled"] = False
    mode = re.search(r'mode\s*=\s*"([^"]+)"', expr)
    if mode and mode.group(1) != "preferred":
        parsed = re.match(r'^(\d+)x(\d+)@([0-9.]+)$', mode.group(1))
        if parsed:
            w, h, r = int(parsed.group(1)), int(parsed.group(2)), float(parsed.group(3))
            best = None
            for raw in item.get("availableModes", []):
                mm = re.match(r'^(\d+)x(\d+)@([0-9.]+)Hz$', raw)
                if mm and int(mm.group(1)) == w and int(mm.group(2)) == h and abs(float(mm.group(3)) - r) <= 0.5:
                    best = (w, h, float(mm.group(3)))
                    break
            if best is None:
                best = (w, h, r)
            item["width"], item["height"], item["refreshRate"] = best
    pos = re.search(r'position\s*=\s*"(-?\d+)x(-?\d+)"', expr)
    if pos:
        item["x"], item["y"] = int(pos.group(1)), int(pos.group(2))
    scale = re.search(r'scale\s*=\s*([0-9]+(?:\.[0-9]+)?)', expr)
    if scale:
        item["scale"] = float(scale.group(1))
    transform = re.search(r'transform\s*=\s*(\d+)', expr)
    if transform:
        item["transform"] = int(transform.group(1))
    mirror = re.search(r'mirror\s*=\s*"([^"]+)"', expr)
    item["mirrorOf"] = mirror.group(1) if mirror else "none"
    vrr = re.search(r'vrr\s*=\s*([0-9]+)', expr)
    if vrr:
        item["vrr"] = vrr.group(1) in ("1", "2")


if name == "hyprctl":
    if (fixture / "hyprctl-failure").exists():
        sys.exit("hyprland socket unavailable")
    state = fixture / "monitors.json"
    if args == ["monitors", "all", "-j"]:
        print(state.read_text())
    elif args == ["version"]:
        print("Hyprland 0.57.2 (fake)")
    elif args == ["configerrors"]:
        print("")
    elif args == ["activeworkspace", "-j"]:
        if (fixture / "activeworkspace-failure").exists():
            sys.exit("activeworkspace unavailable")
        ws_path = fixture / "activeworkspace.json"
        if ws_path.exists():
            print(ws_path.read_text())
        else:
            print(json.dumps({"id": 1, "name": "1", "monitor": "eDP-1", "tiledLayout": "scrolling"}))
    elif len(args) == 2 and args[0] == "eval":
        if (fixture / "eval-failure").exists():
            sys.exit("eval rejected")
        expr = args[1]
        monitors = json.loads(state.read_text())
        if expr.startswith("hl.monitor("):
            apply_lua_monitor(monitors, expr)
        elif expr == 'require("monitors").cycle()':
            sys.exit("legacy monitors Lua should not be invoked")
        elif match := re.fullmatch(r'require\("monitors"\)\.apply\("([a-z0-9-]+)"\)', expr):
            sys.exit("legacy monitors Lua should not be invoked")
        else:
            sys.exit(f"unexpected hyprctl eval: {expr}")
        staged = state.with_suffix(".next")
        staged.write_text(json.dumps(monitors))
        staged.replace(state)
        print("ok")
    else:
        sys.exit(f"unexpected hyprctl request: {args}")
elif name == "busctl":
    def portal_backends():
        path = fixture / "portal-backends.json"
        return json.loads(path.read_text()) if path.exists() else {}

    if "NameHasOwner" in args:
        dest = args[-1]
        stopped = (fixture / "portal-stopped").exists()
        if dest == "org.freedesktop.portal.Desktop":
            print("b false" if stopped else "b true")
        elif dest.startswith("org.freedesktop.impl.portal.desktop."):
            print("b true" if dest in portal_backends() and not stopped else "b false")
        else:
            print("b false")
    elif "GetNameOwner" in args:
        print('s ":1.4"')
    elif "introspect" in args:
        assert "--auto-start=no" in args
        index = args.index("introspect")
        dest, path = args[index + 1], args[index + 2]
        backends = portal_backends()
        if dest not in backends or (fixture / "portal-stopped").exists():
            sys.exit(f"service {dest} is not running")
        assert path == "/org/freedesktop/portal/desktop"
        print("NAME TYPE SIGNATURE RESULT/VALUE FLAGS")
        print("org.freedesktop.DBus.Introspectable interface - - -")
        for interface in backends[dest]:
            print(f"{interface} interface - - -")
    elif "tree" in args:
        assert args[-1] == ":1.4" and "--auto-start=no" in args
        print("/org/freedesktop/portal/desktop/request/1_9/chooser")
        print("/org/freedesktop/portal/desktop/session/1_5/cast")
    else:
        sys.exit(f"unexpected D-Bus request: {args}")
elif name == "pacman":
    if (fixture / "pacman-failure").exists():
        sys.exit("database unavailable")
    if args in (["-Qq"], ["-Qen"]):
        print("example-installed")
    elif args != ["-Qem"]:
        sys.exit("unexpected pacman request")
elif name == "noctalia":
    if (fixture / "noctalia-offline").exists():
        sys.exit("noctalia is not running")
    state = fixture / "noctalia-runtime.json"
    values = json.loads(state.read_text())
    assert args[0] == "msg" and args[2] in values, args
    if args[1] == "config-get":
        print(values[args[2]])
    else:
        assert args[1] == "config-set", args
        blocked = fixture / "noctalia-blocked-key"
        if blocked.exists() and blocked.read_text() == args[2]:
            sys.exit("Noctalia rejected this key")
        tomllib.loads("value = " + args[3])
        values[args[2]] = args[3]
        state.write_text(json.dumps(values))
        print("ok")
else:
    sys.exit(f"unexpected service request {name}")
