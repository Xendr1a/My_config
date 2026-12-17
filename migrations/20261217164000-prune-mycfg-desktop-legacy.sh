# 清理 Hyprland Phase 2 退役的 mycfg-desktop Niri/kanshi 模块及对应旧字节码。
lib_dir="$HOME/.local/lib/mycfg-desktop"

ensure_upgraded_cli() {
  if [[ -f "$lib_dir/display.py" ]] && grep -qE '^[[:space:]]*(from|import)[[:space:]]+kanshi_config\b' "$lib_dir/display.py"; then
    echo '请先运行 install.sh --apply 更新 mycfg-desktop，再清理退役模块' >&2
    exit 1
  fi
  if [[ -f "$lib_dir/integration.py" ]] && grep -qE '^[[:space:]]*(from|import)[[:space:]]+layout\b' "$lib_dir/integration.py"; then
    echo '请先运行 install.sh --apply 更新 mycfg-desktop，再清理退役模块' >&2
    exit 1
  fi
  if [[ -f "$HOME/.local/bin/mycfg-desktop" ]] && grep -qE '^[[:space:]]*(from|import)[[:space:]]+layout\b' "$HOME/.local/bin/mycfg-desktop"; then
    echo '请先运行 install.sh --apply 更新 mycfg-desktop，再清理退役模块' >&2
    exit 1
  fi
}

prune_retired_module() {
  local name="$1"
  shift
  local path="$lib_dir/$name"
  local checksum actual expected
  if [[ ! -e "$path" && ! -L "$path" ]]; then
    echo "退役模块已不存在：$path"
    return 0
  fi
  if [[ ! -f "$path" || -L "$path" ]] || ! checksum=$(sha256sum -- "$path"); then
    echo "退役模块与仓库版本不匹配，保留不动：$path"
    return 0
  fi
  actual="${checksum%% *}"
  for expected in "$@"; do
    if [[ "$actual" == "$expected" ]]; then
      ensure_upgraded_cli
      rm -- "$path"
      echo "已清理退役模块：$path"
      return 0
    fi
  done
  echo "退役模块与仓库版本不匹配，保留不动：$path"
}

prune_stale_bytecode() {
  local cache_dir="$lib_dir/__pycache__"
  local mod pyc
  [[ -d "$cache_dir" && ! -L "$cache_dir" ]] || return 0
  shopt -s nullglob
  for mod in kanshi_config layout; do
    [[ ! -e "$lib_dir/$mod.py" && ! -L "$lib_dir/$mod.py" ]] || continue
    for pyc in "$cache_dir/$mod".*.pyc "$cache_dir/$mod.pyc"; do
      if [[ -f "$pyc" && ! -L "$pyc" ]]; then
        rm -- "$pyc"
        echo "已清理旧字节码：$pyc"
      fi
    done
  done
  shopt -u nullglob
  if [[ -z "$(find "$cache_dir" -mindepth 1 -print -quit)" ]]; then
    rmdir -- "$cache_dir"
  fi
}

# kanshi_config.py 历史版本：82e07dc (main)、443ee6b、bee5115
prune_retired_module 'kanshi_config.py' \
  '365a8ea337dfd448e2247eceef35882cbffbb5acb9287882f88ea6b47d47a06c' \
  'c6d8710d34fe7ea033b1acd2666c3e7fd26615620dafea725394c78617469ac2' \
  'b554b21c6f56fbe1e53f1d63498ed0735668ea73f55b77c39784737653f54bda'

# layout.py 历史版本：82e07dc (main)
prune_retired_module 'layout.py' \
  'a48bba0960b46a469b136a049a2b89dd7ef9a71744ec3908abccdd629c48f563'

prune_stale_bytecode
