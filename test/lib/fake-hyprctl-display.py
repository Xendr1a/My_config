#!/usr/bin/python3
"""Fake hyprctl for mycfg-display tests (state JSON under $MYCFG_DISPLAY_FAKE_STATE)."""
import json
import os
import re
import sys
from pathlib import Path

STATE = Path(os.environ["MYCFG_DISPLAY_FAKE_STATE"])
FAIL = Path(str(STATE) + ".fail")


def load():
    return json.loads(STATE.read_text(encoding="utf-8"))


def save(data):
    tmp = STATE.with_suffix(".next")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(STATE)


def eval_monitor(data, expr):
    name = re.search(r'output\s*=\s*"([^"]+)"', expr)
    if not name:
        return False, "bad monitor rule"
    name = name.group(1)
    monitors = data["monitors"]
    item = next((m for m in monitors if m.get("name") == name), None)
    if item is None:
        item = {"name": name, "width": 0, "height": 0, "refreshRate": 0.0, "scale": 1.0,
                "x": 0, "y": 0, "vrr": False, "disabled": True, "transform": 0,
                "mirrorOf": "none", "availableModes": [], "make": "Fake", "model": name}
        monitors.append(item)
    if re.search(r"disabled\s*=\s*true", expr):
        item["disabled"] = True
        return True, None
    item["disabled"] = False
    mode = re.search(r'mode\s*=\s*"([^"]+)"', expr)
    if mode and mode.group(1) != "preferred":
        parsed = re.match(r"^(\d+)x(\d+)@([0-9.]+)$", mode.group(1))
        if parsed:
            w, h, r = int(parsed.group(1)), int(parsed.group(2)), float(parsed.group(3))
            best = None
            for raw in item.get("availableModes", []):
                mm = re.match(r"^(\d+)x(\d+)@([0-9.]+)Hz$", raw)
                if mm and int(mm.group(1)) == w and int(mm.group(2)) == h and abs(float(mm.group(3)) - r) <= 0.5:
                    best = (w, h, float(mm.group(3)))
                    break
            if best is None:
                if os.environ.get("FAKE_HYPRCTL_STRICT_MODES") == "1":
                    return False, "unsupported mode"
                best = (w, h, r)
            item["width"], item["height"], item["refreshRate"] = best
    pos = re.search(r'position\s*=\s*"(-?\d+)x(-?\d+)"', expr)
    if pos:
        item["x"], item["y"] = int(pos.group(1)), int(pos.group(2))
    scale = re.search(r"scale\s*=\s*([0-9]+(?:\.[0-9]+)?)", expr)
    if scale:
        item["scale"] = float(scale.group(1))
    transform = re.search(r"transform\s*=\s*([0-7])", expr)
    if transform:
        item["transform"] = int(transform.group(1))
    mirror = re.search(r'mirror\s*=\s*"([^"]+)"', expr)
    item["mirrorOf"] = mirror.group(1) if mirror else "none"
    vrr = re.search(r"vrr\s*=\s*([0-2])", expr)
    if vrr:
        item["vrr"] = vrr.group(1) in ("1", "2")
    return True, None


def main():
    args = sys.argv[1:]
    if FAIL.exists():
        sys.stderr.write("fake hyprctl failure\n")
        return 1
    if args == ["version"]:
        print("Hyprland 0.57.2 (fake)")
        return 0
    if args == ["configerrors"]:
        print("")
        return 0
    if args == ["monitors", "all", "-j"]:
        print(json.dumps(load()["monitors"]))
        return 0
    if args == ["clients", "-j"]:
        print(json.dumps(load().get("clients", [])))
        return 0
    if args == ["workspaces", "-j"]:
        print(json.dumps(load().get("workspaces", [])))
        return 0
    if args == ["activeworkspace", "-j"]:
        print(json.dumps(load().get("activeworkspace", {"id": 1, "name": "1", "monitor": "eDP-1", "tiledLayout": "scrolling"})))
        return 0
    if args and args[0] == "eval":
        data = load()
        for expr in args[1].split("\n"):
            if "hl.dispatch(" in expr:
                data.setdefault("dispatches", []).append(expr)
                continue
            ok, err = eval_monitor(data, expr)
            if not ok:
                print(err or "eval error")
                return 1
        save(data)
        print("ok")
        return 0
    if args and args[0] == "dispatch":
        print("ok")
        return 0
    sys.stderr.write(f"unexpected hyprctl args: {args}\n")
    return 1


if __name__ == "__main__":
    sys.exit(main())
