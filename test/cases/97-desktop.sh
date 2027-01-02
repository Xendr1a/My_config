#!/usr/bin/env bash
set -euo pipefail
source "$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)/../lib/base-test.sh"
require_command python3
require_command xdg-mime
python3 "$ROOT/test/lib/desktop-test.py" "$ROOT"
python3 - "$ROOT/noctalia/settings.toml" <<'PY'
import sys, tomllib
with open(sys.argv[1], "rb") as stream:
    data = tomllib.load(stream)
templates = data["theme"]["templates"]["builtin_ids"]
assert "hyprland" in templates and "kitty" in templates and "niri" not in templates
assert data["theme"]["source"] == "builtin"
assert data["theme"]["builtin"] == "Tokyo-Night"
assert data["theme"]["custom_palette"] == "GitHub-Cobalt"
assert data["shell"]["polkit_agent"] is True
screenshot = data["shell"]["screenshot"]
assert screenshot["annotate"] is True
assert screenshot["confirm_region"] is True
assert screenshot["save_to_file"] is False
assert screenshot["skip_annotate_on_copy_save"] is True
PY
pass 'Noctalia 种子配置为 builtin Tokyo-Night、启用 polkit agent、区域截图确认/按需标注且默认不落盘，并移除 niri 模板'
python3 - "$ROOT" <<'PY' || fail 'mycfg-display 默认方案、Lua 集成与 Noctalia 插件引用一致'
import json
import sys
from pathlib import Path

root = Path(sys.argv[1])
store = json.loads((root / "local/share/mycfg-display/default-profiles.json").read_text(encoding="utf-8"))
profiles = store["profiles"]
assert {"laptop", "external", "extend", "mirror", "custom"} <= set(profiles)
kinds = {name: spec["kind"] for name, spec in profiles.items()}
assert kinds["laptop"] == "internal-only" and kinds["external"] == "external-only"
assert kinds["extend"] == "extend" and kinds["mirror"] == "mirror" and kinds["custom"] == "fixed"
for name, spec in profiles.items():
    assert spec["label"] and spec["description"]
assert store["hotplug"]["on_external_connected"] in profiles
assert store["hotplug"]["on_external_disconnected"] in profiles

monitors_lua = (root / "hypr/monitors.lua").read_text(encoding="utf-8")
assert "TOPOLOGY_PROFILES" not in monitors_lua and "docked-dp" not in monitors_lua
assert "mycfg-display cycle" in monitors_lua and "mycfg-display lid close" in monitors_lua
assert 'output = "",' in monitors_lua
hyprland_lua = (root / "hypr/hyprland.lua").read_text(encoding="utf-8")
assert "mycfg-display daemon --ensure" in hyprland_lua
launcher = (root / "noctalia/plugins/mycfg-desktop/launcher.luau").read_text(encoding="utf-8")
assert "display-status" in launcher and "docked-dp" not in launcher
panel = (root / "noctalia/plugins/mycfg-desktop/panel.luau").read_text(encoding="utf-8")
assert "mycfg-display-gui" not in panel and "docked-dp" not in panel
bar = (root / "noctalia/plugins/mycfg-desktop/display-bar.luau").read_text(encoding="utf-8")
assert "barWidget.render" in bar and "xendr1a/mycfg-desktop:displays" in bar
assert 'tr("bar.tooltip"' in bar and "on_surface_variant" in bar
display_panel = (root / "noctalia/plugins/mycfg-desktop/display-panel.luau").read_text(encoding="utf-8")
assert "onDisplaysDrop" in display_panel and "apply-layout" in display_panel and "--json" in display_panel
assert 'tr("pending.title"' in display_panel and "mycfg-display-gui" not in display_panel
assert "openFullManager" not in display_panel and "advanced_gui" not in display_panel
assert "quickProfiles" in display_panel and "advancedOpen" in display_panel and 'tr("action.more"' in display_panel
display_shortcut = (root / "noctalia/plugins/mycfg-desktop/display-shortcut.luau").read_text(encoding="utf-8")
assert 'tr("shortcut.label"' in display_shortcut and "togglePanel" in display_shortcut
assert '"xendr1a/mycfg-desktop:displays-shortcut"' in (root / "noctalia/config.toml").read_text(encoding="utf-8")
cli = root / "local/bin/mycfg-desktop"
assert cli.stat().st_mode & 0o111
assert "display-gui" not in cli.read_text(encoding="utf-8")
assert (root / "local/bin/mycfg-display").is_file() and (root / "local/bin/mycfg-display").stat().st_mode & 0o111
assert not (root / "local/bin/mycfg-display-gui").exists()
assert not (root / "local/share/applications/mycfg-display.desktop").exists()
for module in ("backend", "layout", "profiles", "rollback", "hotplug", "config", "log", "cli"):
    assert (root / f"local/lib/mycfg-display/{module}.py").is_file(), module
assert not (root / "local/lib/mycfg-display/gui.py").exists()
PY
pass 'mycfg-display 默认方案、Lua 集成与 Noctalia 插件引用一致'
if command -v noctalia >/dev/null 2>&1; then
  noctalia plugins lint "$ROOT/noctalia/plugins/mycfg-desktop"
  noctalia config validate "$ROOT/noctalia/config.toml"
  noctalia config validate "$ROOT/noctalia/settings.toml"
  pass 'Noctalia 已装版本的插件 lint 和声明式配置验证'
fi
