#!/usr/bin/env bash
set -euo pipefail
source "$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)/../lib/base-test.sh"

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
capture_home="$tmp/home with spaces"
mkdir -p "$capture_home/.local/bin"
for file in local/bin/screenshot-annotate; do
  assert_file "$ROOT/$file" "$file 存在"
  [[ -x "$ROOT/$file" ]] || fail "$file 可执行"
  pass "$file 可执行"
  bash -n "$ROOT/$file" || fail "$file 语法"
  pass "$file 语法"
  cp -- "$ROOT/$file" "$capture_home/.local/bin/"
done

# Check the actual spawn-sh command and its installed target under a clean HOME.
for name in screenshot-annotate; do
  case "$name" in
    screenshot-annotate) bind='Mod\+Shift\+S' ;;
  esac
  grep -qE "^[[:space:]]*$bind[[:space:]].*\{[[:space:]]*spawn-sh \"exec ~/\.local/bin/$name\";[[:space:]]*\}" "$ROOT/niri/config.kdl" ||
    fail "niri 绑定使用可展开的 spawn-sh：$name"
  pass "niri 绑定使用可展开的 spawn-sh：$name"
  awk -F '\t' -v src="local/bin/$name" -v dst="~/.local/bin/$name" \
    '$1 == src && $2 == dst && $3 == "user" {found=1} END {exit !found}' "$ROOT/MANIFEST.tsv" ||
    fail "绑定脚本在 MANIFEST 中：$name"
  resolved=$(HOME="$capture_home" sh -c "command -v ~/.local/bin/$name") || fail "shell 能解析绑定命令：$name"
  assert_eq "$capture_home/.local/bin/$name" "$resolved" "shell 能解析绑定命令：$name"
done

# Manggo 原生截图翻译绑定，且不再保留 Mod+Shift+O Tesseract OCR 绑定
grep -qE '^[[:space:]]*Mod\+S[[:space:]].*\{[[:space:]]*spawn "manggo" "--action" "screenshot-translation";[[:space:]]*\}' "$ROOT/niri/config.kdl" ||
  fail 'Mod+S 直接调用 Manggo 原生 screenshot-translation'
pass 'Mod+S 直接调用 Manggo 原生 screenshot-translation'
! grep -qE '^[[:space:]]*Mod\+Shift\+O[[:space:]]' "$ROOT/niri/config.kdl" ||
  fail '已移除 Mod+Shift+O OCR 绑定'
pass '已移除 Mod+Shift+O OCR 绑定'
grep -q -- '--action selection-text "\$selected"' "$ROOT/niri/config.kdl" ||
  fail 'Mod+A 使用 Manggo 1.4+ selection-text 位置参数'
pass 'Mod+A 使用 Manggo 1.4+ selection-text 位置参数'
! grep -q -- '--action selection-translation' "$ROOT/niri/config.kdl" ||
  fail 'Mod+A 空选区不再回退到 selection-translation'
pass 'Mod+A 空选区不再回退到 selection-translation'

# 兜底：以后再加 spawn "xxx" 时，命令必须在系统 PATH 里，否则键位会静默失效
while read -r cmd; do
  [[ -n "$cmd" ]] || continue
  PATH=/usr/local/sbin:/usr/local/bin:/usr/bin command -v -- "$cmd" >/dev/null 2>&1 ||
    fail "spawn 引用的 $cmd 必须在系统 PATH（否则改用 spawn-sh 展开 ~）"
  pass "spawn 引用的 $cmd 在系统 PATH"
done < <(sed -n 's/.*{[[:space:]]*spawn "\([^"]*\)".*/\1/p' "$ROOT/niri/config.kdl" | sort -u)

# 选区必须走 niri 截图 UI：grim+slurp 是实时画面，不冻结
for file in local/bin/screenshot-annotate; do
  grep -q 'niri msg action screenshot' "$ROOT/$file" || fail "使用 niri 截图 UI（冻结画面）：$file"
  pass "使用 niri 截图 UI：$file"
  if grep -v '^[[:space:]]*#' "$ROOT/$file" | grep -q 'slurp'; then
    fail "不再用 slurp 选区（不冻结）：$file"
  fi
  pass "不再用 slurp 选区：$file"
done

# satty 的几个参数是版本敏感的，缺一个脚本就会失败
if command -v satty >/dev/null 2>&1; then
  help=$(satty --help 2>&1)
  for flag in --save-after-copy --actions-on-enter --early-exit --copy-command; do
    grep -q -- "$flag" <<< "$help" || fail "satty 支持 $flag"
    pass "satty 支持 $flag"
  done
else
  skip 'satty 参数检查' '缺少命令：satty'
fi
