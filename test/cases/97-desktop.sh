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
assert data["theme"]["custom_palette"] == "GitHub-Cobalt"
PY
pass 'Noctalia 种子配置保留 GitHub-Cobalt 并移除 niri 模板'
if command -v noctalia >/dev/null 2>&1; then
  noctalia plugins lint "$ROOT/noctalia/plugins/mycfg-desktop"
  noctalia config validate "$ROOT/noctalia/config.toml"
  noctalia config validate "$ROOT/noctalia/settings.toml"
  pass 'Noctalia 已装版本的插件 lint 和声明式配置验证'
fi
