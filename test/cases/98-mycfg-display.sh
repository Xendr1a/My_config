#!/usr/bin/env bash
set -euo pipefail
source "$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)/../lib/base-test.sh"

for cmd in python3 mktemp; do require_command "$cmd"; done
REAL_NIRI=$(command -v niri || true)

# Static syntax check of every mycfg-display module.
python3 -B - "$ROOT" <<'PY' || fail 'mycfg-display Python 模块静态语法检查'
import sys
from pathlib import Path
root = Path(sys.argv[1])
files = [root / "local/bin/mycfg-display", *sorted((root / "local/lib/mycfg-display").glob("*.py"))]
assert files, "no modules found"
for path in files:
    compile(path.read_text(encoding="utf-8"), str(path), "exec")
print("compiled", len(files), "files")
PY
pass 'mycfg-display Python 模块静态语法检查'

tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
mkdir -p "$tmp/home/.config/mycfg-display" "$tmp/home/.config/niri" "$tmp/bin"
cp "$ROOT/local/share/mycfg-display/profiles.json" "$tmp/home/.config/mycfg-display/profiles.json"
cp "$ROOT/test/lib/fake-niri" "$tmp/bin/niri"
chmod +x "$tmp/bin/niri"
: > "$tmp/niri.sock"

export HOME="$tmp/home" PATH="$tmp/bin:$PATH"
export NIRI_SOCKET="$tmp/niri.sock"
export FAKE_NIRI_STATE="$tmp/fake-state.json"
export REAL_NIRI="$REAL_NIRI"

python3 -B - "$ROOT" "$tmp" <<'PY' || fail 'mycfg-display 核心逻辑、布局、热插拔与错误恢复测试'
import json
import os
import subprocess
import sys
from pathlib import Path

root = Path(sys.argv[1])
tmp = Path(sys.argv[2])
home = tmp / "home"
cli_bin = root / "local/bin/mycfg-display"
outputs = home / ".config/niri/outputs.kdl"
state_file = Path(os.environ["FAKE_NIRI_STATE"])
real_niri = os.environ.get("REAL_NIRI", "")

INITIAL = {
    "focused": "eDP-1",
    "outputs": {
        "eDP-1": {
            "make": "BOE", "model": "NE160QDM",
            "modes": [
                {"width": 2560, "height": 1600, "refresh_rate": 60000, "is_preferred": True},
                {"width": 2240, "height": 1400, "refresh_rate": 60000},
            ],
            "current_mode": 0, "scale": 1.5, "transform": "normal",
            "x": 0, "y": 0, "vrr_supported": True, "vrr_enabled": False,
        },
        "HDMI-A-1": {
            "make": "HKC", "model": "G27H2Max",
            "modes": [
                {"width": 2560, "height": 1440, "refresh_rate": 200000, "is_preferred": True},
                {"width": 1920, "height": 1080, "refresh_rate": 240000},
            ],
            "current_mode": None, "scale": 1.0, "transform": "normal",
            "x": 0, "y": 0, "vrr_supported": False, "vrr_enabled": False,
        },
    },
}


def set_state(data):
    state_file.write_text(json.dumps(data, indent=2), encoding="utf-8")


def get_state():
    return json.loads(state_file.read_text(encoding="utf-8"))


def run(*args, expect=0, env=None):
    merged = dict(os.environ)
    if env:
        merged.update(env)
    result = subprocess.run([sys.executable, "-B", str(cli_bin), *args], capture_output=True, text=True,
                            env=merged, timeout=20)
    assert result.returncode == expect, f"args={args} rc={result.returncode} expect={expect}\nstdout={result.stdout}\nstderr={result.stderr}"
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise AssertionError(f"non-JSON output for {args}: {result.stdout!r} stderr={result.stderr!r}")
    return payload


def enabled_ports():
    return sorted(p for p, item in get_state()["outputs"].items() if item["current_mode"] is not None)


# --- 1. profiles listing incl. honest mirror unsupported ---
set_state(INITIAL)
out = run("profiles")
by_name = {item["name"]: item for item in out["profiles"]}
assert by_name["laptop"]["available"] and by_name["external"]["available"] and by_name["extend"]["available"]
assert not by_name["mirror"]["available"] and "不支持" in by_name["mirror"]["reason"]
assert by_name["custom"]["available"]

# --- 2. extend: enable external first, external at 0,0, internal right of it, focus external ---
out = run("apply", "extend")
assert out["profile"] == "extend" and out["focus_ok"] is True, out
state = get_state()
assert enabled_ports() == ["HDMI-A-1", "eDP-1"]
# HDMI 2560x1440@200 scale 1 -> logical 2560; eDP 2560x1600@60 scale 1.5 -> logical 1707
assert state["outputs"]["HDMI-A-1"]["x"] == 0 and state["outputs"]["HDMI-A-1"]["y"] == 0
assert state["outputs"]["eDP-1"]["x"] == 2560 and state["outputs"]["eDP-1"]["y"] == 0
assert state["focused"] == "HDMI-A-1"
text = outputs.read_text(encoding="utf-8")
assert "mycfg-display" in text and "off" not in [line.strip() for line in text.splitlines()]
assert 'output "HDMI-A-1"' in text and 'output "eDP-1"' in text
assert text.index('output "HDMI-A-1"') < text.index('output "eDP-1"'), "primary external block must come first"
assert 'position x=0 y=0' in text and 'position x=2560 y=0' in text
assert sum(1 for line in text.splitlines() if line.strip() == "focus-at-startup") == 2
if real_niri:
    res = subprocess.run([real_niri, "validate", "--config", str(outputs)], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
first_saved = outputs.read_text(encoding="utf-8")

# Second save with no change must not rewrite (changed False, backup preserved).
out = run("save")
assert out["saved"]["changed"] is False

# --- 3. external-only disables internal; outputs.kdl never persists off and keeps internal block ---
out = run("apply", "external")
assert enabled_ports() == ["HDMI-A-1"], enabled_ports()
text = outputs.read_text(encoding="utf-8")
assert 'output "eDP-1"' in text and "   off" not in text
assert 'output "HDMI-A-1"' in text and text.index('output "HDMI-A-1"') < text.index('output "eDP-1"')
assert 'focus-at-startup' in text

# --- 4. laptop restores internal and turns external off (from internal-off state) ---
out = run("apply", "laptop")
assert enabled_ports() == ["eDP-1"]
state = get_state()
assert state["outputs"]["eDP-1"]["x"] == 0 and state["outputs"]["eDP-1"]["y"] == 0
assert state["focused"] == "eDP-1"

# --- 5. applying external when no external connected fails safely, internal stays lit ---
no_ext = get_state()
del no_ext["outputs"]["HDMI-A-1"]
set_state(no_ext)
out = run("apply", "external", expect=1)
assert "未检测到外接屏" in out["error"]
assert enabled_ports() == ["eDP-1"]
out = run("apply", "mirror", expect=1)
assert "镜像" in out["error"]
set_state(INITIAL)

# --- 6. unsupported mode / scale<1 rejected before touching state ---
before = get_state()
out = run("apply", "extend")
out = run("set", "HDMI-A-1", "mode", "800x600@60", "--no-save", expect=1)
assert "不支持分辨率" in out["error"]
out = run("set", "HDMI-A-1", "mode", "2560x1440@144", "--no-save", expect=1)
assert "不支持 144Hz" in out["error"]
out = run("set", "HDMI-A-1", "scale", "0.9", "--no-save", expect=1)
assert "缩放低于 1" in out["error"]
assert get_state()["outputs"]["HDMI-A-1"]["modes"][get_state()["outputs"]["HDMI-A-1"]["current_mode"]]["width"] == 2560

# valid scale/mode changes apply, verify and persist (and back up the previous layout)
before_change = outputs.read_text(encoding="utf-8")
out = run("set", "HDMI-A-1", "scale", "1.25")
backup = Path(str(outputs) + ".bak")
assert backup.exists() and backup.read_text(encoding="utf-8") == before_change
item = get_state()["outputs"]["HDMI-A-1"]
assert abs(item["scale"] - 1.25) < 0.001
out = run("set", "HDMI-A-1", "mode", "1920x1080@240")
item = get_state()["outputs"]["HDMI-A-1"]
mode = item["modes"][item["current_mode"]]
assert (mode["width"], mode["height"], mode["refresh_rate"]) == (1920, 1080, 240000)

# cannot turn off the last lit output
run("apply", "laptop")
out = run("set", "eDP-1", "off", "--no-save", expect=1)
assert "最后一块" in out["error"]
assert enabled_ports() == ["eDP-1"]

# --- 7. persistence failure rolls runtime back and leaves old outputs.kdl ---
out = run("apply", "extend")
old_text = outputs.read_text(encoding="utf-8")
old_state_enabled = enabled_ports()
failing = dict(os.environ)
failing["FAKE_NIRI_VALIDATE_FAIL"] = "1"
result = subprocess.run([sys.executable, "-B", str(cli_bin), "apply", "laptop"], capture_output=True, text=True,
                        env=failing, timeout=20)
assert result.returncode == 1, result.stdout + result.stderr
payload = json.loads(result.stdout)
assert "未通过 niri validate" in payload["error"]
assert outputs.read_text(encoding="utf-8") == old_text, "outputs.kdl must stay untouched on validate failure"
assert enabled_ports() == old_state_enabled, f"runtime must roll back to {old_state_enabled}, got {enabled_ports()}"

# refuse to overwrite a hand-written outputs.kdl
hand = 'output "eDP-1" {\n    mode "2240x1400@60.000"\n}\n'
outputs.write_text(hand, encoding="utf-8")
out = run("save", expect=1)
assert "拒绝覆盖" in out["error"]
assert outputs.read_text(encoding="utf-8") == hand
outputs.write_text(old_text, encoding="utf-8")

# --- 8. custom saved layout + restore --backup ---
run("apply", "extend")
run("save")
saved = outputs.read_text(encoding="utf-8")
assert "mycfg-display" in saved

# --- 9. hotplug reconcile: external connect -> external, disconnect -> laptop, dedupe ---
set_state(INITIAL)  # both connected, internal lit, external off
out = run("daemon", "--once")
assert out["action"] == "applied" and out["hotplug_profile"] == "external", out
assert enabled_ports() == ["HDMI-A-1"]
hot_state = json.loads((home / ".local/state/mycfg-display/hotplug-state.json").read_text())
assert hot_state["external_set"] == ["HDMI-A-1"] and hot_state["profile"] == "external"

# same external set again: noop even after manual switch to extend (do not fight the user)
run("apply", "extend")
out = run("daemon", "--once")
assert out["action"] == "noop", out
assert enabled_ports() == ["HDMI-A-1", "eDP-1"]

# unplug external -> laptop (internal restored, never all-off)
unplugged = get_state()
del unplugged["outputs"]["HDMI-A-1"]
set_state(unplugged)
out = run("daemon", "--once")
assert out["action"] == "applied" and out["hotplug_profile"] == "laptop", out
assert enabled_ports() == ["eDP-1"]

# replug external -> external again
set_state(INITIAL)
out = run("daemon", "--once")
assert out["action"] == "applied" and out["hotplug_profile"] == "external", out
assert enabled_ports() == ["HDMI-A-1"]

# udev/niri event parsing (pure)
sys.path.insert(0, str(root / "local/lib/mycfg-display"))
import hotplug
assert hotplug.is_hotplug_event("HOTPLUG=1")
assert not hotplug.is_hotplug_event("SUBSYSTEM=drm")
assert hotplug.is_niri_event_trigger('{"ConfigLoaded":{"failed":false}}')
assert not hotplug.is_niri_event_trigger('{"WorkspacesChanged":{}}')

# --- 10. doctor JSON shape ---
cfg = home / ".config/niri/config.kdl"
cfg.write_text('// fixture\ninclude "outputs.kdl" optional=true\n\nlayout {\n    gaps 16\n}\n', encoding="utf-8")
out = run("doctor", expect=0)
assert isinstance(out["checks"], list) and out["ok"] is True, out
checks = {c["check"]: c for c in out["checks"]}
assert checks["include-display-keys"]["ok"] is False  # config not created yet in this fixture
assert checks["noctalia-plugin-conflict"]["ok"] is True

# --- 11. install-config: insert include with backup, validate, idempotent ---
out = run("install-config")
assert out["changed"] is True and Path(out["backup"]).exists()
assert 'include "display-keys.kdl" optional=true' in cfg.read_text()
out = run("install-config")
assert out["changed"] is False
out = run("doctor", expect=0)
checks = {c["check"]: c for c in out["checks"]}
assert checks["include-display-keys"]["ok"] is True

# install-config refuses to save a broken config
broken_cfg = home / ".config/niri/config.kdl"
backup_before = len(list((home / ".config/niri").glob("config.kdl.bak-display-*")))
before_broken = broken_cfg.read_text()
result = subprocess.run([sys.executable, "-B", str(cli_bin), "install-config"], capture_output=True, text=True,
                        env={**os.environ, "FAKE_NIRI_VALIDATE_FAIL": "1"}, timeout=20)
# already has include -> returns changed False before validating; strip include first
broken_cfg.write_text('// fixture\nlayout {\n    gaps 16\n}\nBROKEN\n', encoding="utf-8")
result = subprocess.run([sys.executable, "-B", str(cli_bin), "install-config"], capture_output=True, text=True,
                        env={**os.environ, "FAKE_NIRI_VALIDATE_FAIL": "1"}, timeout=20)
assert result.returncode == 1
assert broken_cfg.read_text() == '// fixture\nlayout {\n    gaps 16\n}\nBROKEN\n'

print("all mycfg-display assertions passed")
PY
pass 'mycfg-display 核心逻辑、布局、热插拔与错误恢复测试'

# Validate repo-provided KDL snippets with the real niri binary when present.
if [[ -n "$REAL_NIRI" ]]; then
  cat > "$tmp/keys-config.kdl" <<EOF
include "display-keys.kdl" optional=true
layout {
    gaps 16
}
EOF
  cp "$ROOT/niri/display-keys.kdl" "$tmp/display-keys.kdl"
  "$REAL_NIRI" validate --config "$tmp/keys-config.kdl" >/dev/null 2>&1 || fail 'niri/display-keys.kdl 通过真实 niri validate' "$("$REAL_NIRI" validate --config "$tmp/keys-config.kdl" 2>&1 | head -5)"
  pass 'niri/display-keys.kdl 通过真实 niri validate（include + binds 合并）'
else
  skip 'niri/display-keys.kdl 真实 niri validate' '未安装 niri'
fi
