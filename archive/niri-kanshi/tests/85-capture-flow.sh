#!/usr/bin/env bash
set -euo pipefail
source "$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)/../lib/base-test.sh"

for cmd in mktemp find sort; do require_command "$cmd"; done
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/bin" "$tmp/shots" "$tmp/work"
export CAPTURE_TEST_ROOT="$tmp" TMPDIR="$tmp/work"
printf 'fake-png\x00\x00\x00\x00IEND\xae\x42\x60\x82' > "$tmp/complete-png"

# niri 桩：解析 --path，延迟写一张假图（模拟选区完成后落盘）
cat > "$tmp/bin/niri" <<'STUB'
#!/usr/bin/env bash
[[ "$1 $2" == 'msg action' && "$3" == screenshot ]] || exit 1
while [[ $# -gt 0 ]]; do
  [[ "$1" == --path ]] && out="$2"
  shift
done
[[ "${out:-}" == /* ]] || exit 1
printf '%s\n' "$out" > "$CAPTURE_TEST_ROOT/capture-path"
case "${CAPTURE_MODE:-ok}" in
  cancel) exit 0 ;;
  fail) exit 7 ;;
esac
(
  sleep 0.2
  if [[ "${CAPTURE_MODE:-ok}" == partial ]]; then
    printf 'fake-png' > "$out"
    sleep 0.4
  fi
  cat "$CAPTURE_TEST_ROOT/complete-png" > "$out"
) >/dev/null 2>&1 &
STUB
# satty 桩：把输入原样留在输出位置
cat > "$tmp/bin/satty" <<'STUB'
#!/usr/bin/env bash
[[ "${SATTY_MODE:-ok}" != fail ]] || exit 8
while [[ $# -gt 0 ]]; do
  [[ "$1" == --filename || "$1" == --output-filename ]] && last="$2"
  [[ "$1" == --filename ]] && in="$2"
  [[ "$1" == --output-filename ]] && out="$2"
  shift
done
[[ -n "${in:-}" && -n "${out:-}" ]] || exit 1
cmp -s -- "$in" "$CAPTURE_TEST_ROOT/complete-png" || exit 2
printf 'annotated' > "$out"
STUB
printf '#!/usr/bin/env bash\necho "2000-01-01 00-00-00"\n' > "$tmp/bin/date"
printf '#!/usr/bin/env bash\ncat > "%s/clipboard"\n' "$tmp" > "$tmp/bin/wl-copy"
printf '#!/usr/bin/env bash\nprintf "%%s\\n" "$*" >> "%s/notify"\n' "$tmp" > "$tmp/bin/notify-send"
# Cancellation skips the 60-second polling budget without changing the scripts.
export REAL_SEQ="$(command -v seq)"
cat > "$tmp/bin/seq" <<'STUB'
#!/usr/bin/env bash
if [[ "${CAPTURE_MODE:-ok}" == cancel ]]; then exit 0; fi
exec "$REAL_SEQ" "$@"
STUB
chmod +x "$tmp/bin/"*
export PATH="$tmp/bin:$PATH"

# 预置三张旧图，保留数设成 2
for i in 1 2 3; do
  printf 'old' > "$tmp/shots/shot-$i.png"
  touch -d "-$((10 - i)) minutes" "$tmp/shots/shot-$i.png"
done

export SCREENSHOT_DIR="$tmp/shots" SCREENSHOT_KEEP=2
CAPTURE_MODE=partial "$ROOT/local/bin/screenshot-annotate" || fail 'screenshot-annotate 等到完整图片'
pass 'screenshot-annotate 等到完整图片'
count=$(find "$tmp/shots" -name '*.png' | wc -l)
assert_eq 2 "$count" '按 SCREENSHOT_KEEP 保留张数'
[[ -e "$tmp/shots/shot-3.png" ]] || fail '最新的旧图被保留'
pass '最新的旧图被保留'
[[ ! -e "$tmp/shots/shot-1.png" ]] || fail '最旧的图被清掉'
pass '最旧的图被清掉'
newest=$(find "$tmp/shots" -name '*.png' ! -name 'shot-*' | head -1)
[[ -n "$newest" ]] || fail '产生了新截图'
pass '产生了新截图'
assert_eq annotated "$(cat "$newest")" 'satty 的输出写回同一张图'

for script in screenshot-annotate; do
  for mode in cancel fail; do
    status=0
    CAPTURE_MODE="$mode" SCREENSHOT_DIR="$tmp/$script-$mode" "$ROOT/local/bin/$script" || status=$?
    if [[ "$mode" == cancel ]]; then expected=0; else expected=1; fi
    assert_eq "$expected" "$status" "$script 的 $mode 退出码"
    [[ ! -e "$(cat "$tmp/capture-path")" ]] || fail "$script 的 $mode 不留截图"
    pass "$script 的 $mode 不留截图"
  done
done

status=0
SATTY_MODE=fail SCREENSHOT_DIR="$tmp/satty-failure" "$ROOT/local/bin/screenshot-annotate" || status=$?
assert_eq 8 "$status" 'satty 失败保留退出码'
cmp -s -- "$(cat "$tmp/capture-path")" "$tmp/complete-png" || fail 'satty 失败仍保留原图'
pass 'satty 失败仍保留原图'

# 文件名含空格：旧实现用 xargs 会把路径拆成多个参数，误删 cwd 里的同名文件
mkdir -p "$tmp/spadecoy" "$tmp/work2"
printf old > "$tmp/spadecoy/old image.png"
touch -d '-10 minutes' "$tmp/spadecoy/old image.png"
printf new > "$tmp/spadecoy/new.png"
touch -d '-1 minute' "$tmp/spadecoy/new.png"
: > "$tmp/work2/old"
: > "$tmp/work2/image.png"
(cd "$tmp/work2" && SCREENSHOT_KEEP=1 SCREENSHOT_DIR="$tmp/spadecoy" "$ROOT/local/bin/screenshot-annotate") ||
  fail '含空格文件名的清理跑通'
pass '含空格文件名的清理跑通'
[[ ! -e "$tmp/spadecoy/old image.png" ]] || fail '含空格文件名被正确删除'
pass '含空格文件名被正确删除'
[[ -e "$tmp/work2/old" && -e "$tmp/work2/image.png" ]] || fail '不误删当前目录的无关文件'
pass '不误删当前目录的无关文件'

old_png=$'old image\ndecoy.png'
printf old > "$tmp/spadecoy/$old_png"
touch -d '-10 minutes' "$tmp/spadecoy/$old_png"
: > "$tmp/work2/decoy.png"
(cd "$tmp/work2" && SCREENSHOT_KEEP=1 SCREENSHOT_DIR="$tmp/spadecoy" "$ROOT/local/bin/screenshot-annotate") ||
  fail '含换行文件名的清理跑通'
[[ ! -e "$tmp/spadecoy/$old_png" && -e "$tmp/work2/decoy.png" ]] || fail '换行不拆分清理路径'
pass '换行不拆分清理路径'

mkdir -p "$tmp/shots with spaces"
printf old > "$tmp/shots with spaces/old image.png"
for _ in 1 2; do
  (cd "$tmp" && SCREENSHOT_KEEP=0 SCREENSHOT_DIR='shots with spaces' "$ROOT/local/bin/screenshot-annotate") ||
    fail '支持含空格的相对截图目录'
done
assert_eq 3 "$(find "$tmp/shots with spaces" -name '*.png' | wc -l)" '同一秒内截图各自存盘且 SCREENSHOT_KEEP=0 不删旧图'

status=0
SCREENSHOT_KEEP=-1 "$ROOT/local/bin/screenshot-annotate" || status=$?
assert_eq 2 "$status" '非法保留张数取消截图操作'

[[ -z "$(find "$TMPDIR" -mindepth 1 -print -quit)" ]] || fail '截图各分支均清理临时图'
pass '截图各分支均清理临时图'
