# Phase 3：清理退役的 Niri / kanshi / niri-screenshare / satty 截图配置。
# 只删除与归档版本 SHA-256 一致的普通文件和目标精确匹配的 wants 符号链接；
# 用户修改、符号链接和漂移的 Noctalia 运行时主题保留并打印人工处理提示。
retired_manifest_entries=(
  'niri/config.kdl'
  'niri/mycfg-layout.kdl'
  'niri/noctalia.kdl'
  'xdg-desktop-portal/niri-portals.conf'
  'kanshi/config'
  'local/bin/screenshot-annotate'
  'systemd/user/kanshi.service'
  'systemd/user/kanshi.service.d/10-not-hyprland.conf'
  'systemd/user/niri-screenshare.service.d/10-mycfg-no-portal-config.conf'
)

if [[ -z "${MYCONFIG_REPO:-}" || ! -f "$MYCONFIG_REPO/MANIFEST.tsv" ]]; then
  echo "找不到 Phase 3 仓库的 MANIFEST.tsv（MYCONFIG_REPO=${MYCONFIG_REPO:-未设置}）；请先更新仓库。" >&2
  exit 1
fi
manifest="$MYCONFIG_REPO/MANIFEST.tsv"
for entry in "${retired_manifest_entries[@]}"; do
  if awk -F '\t' -v src="$entry" '$1 == src { found = 1 } END { exit !found }' "$manifest"; then
    echo "MANIFEST.tsv 仍包含退役条目 $entry；请先更新到 Phase 3 并运行 install.sh --apply，再执行本迁移。" >&2
    exit 1
  fi
done

prune_regular() {
  local path="$1"
  shift
  local checksum actual expected matched=0
  if [[ ! -e "$path" && ! -L "$path" ]]; then
    echo "已不存在：$path"
    return 0
  fi
  if [[ ! -f "$path" || -L "$path" ]]; then
    echo "不是普通文件或为符号链接，保留不动：$path"
    return 0
  fi
  if ! checksum=$(sha256sum -- "$path"); then
    echo "无法计算哈希，保留不动：$path"
    return 0
  fi
  actual="${checksum%% *}"
  for expected in "$@"; do
    if [[ "$actual" == "$expected" ]]; then
      matched=1
      break
    fi
  done
  if [[ "$matched" -eq 1 ]]; then
    rm -- "$path"
    echo "已清理退役配置：$path"
  else
    echo "内容不匹配，保留不动：$path"
  fi
}

prune_regular "$HOME/.config/niri/config.kdl" \
  '8d84d4b2fbdbb8c212fe12f8bb1ab49b8127180fe28e3ab37629f3d110ddb2f6'
prune_regular "$HOME/.config/niri/mycfg-layout.kdl" \
  'e2c48d2c46a5b6e0818a2864e5dcc1163f9db56a5f5dd3fb8910b45a47486a42'
prune_regular "$HOME/.config/kanshi/config" \
  '10b2c5c268b4eeb57ab4a2f73fc310ab80d52f2a47524f445959225ebf7eb99d'
prune_regular "$HOME/.config/xdg-desktop-portal/niri-portals.conf" \
  'f3cbe45c54b3e96677d8c159e095c29974ede9a26107ec516d6bc20db76c49e0'
# 通用 portals.conf 由 niri-screenshare 自动创建；当前 Hyprland 使用 hyprland-portals.conf。
prune_regular "$HOME/.config/xdg-desktop-portal/portals.conf" \
  '42de0a82b3daa4eb1659063fc0ed0428b63f5c3e656935ced967a02296aa211f'
prune_regular "$HOME/.config/systemd/user/kanshi.service" \
  '4528139e4e3261ce58d5be411ffb1888e3fbee657934824dcada43cb27843d33'
prune_regular "$HOME/.config/systemd/user/kanshi.service.d/10-not-hyprland.conf" \
  '1c19aaef097ff09c59d455711d9352883f7c7dbd9e61f35157fb01083d8e372d'
prune_regular "$HOME/.config/systemd/user/niri-screenshare.service.d/10-mycfg-no-portal-config.conf" \
  'f708e6b9923b2263ac7b1b52ee0736c5fb7465815c9d031d0afd01cd83d3fb1f'
prune_regular "$HOME/.local/bin/screenshot-annotate" \
  '7b44295b7e4baba5f3a6fef7f920acf3e993d39a18297b5478ca880419807673'

noctalia_theme="$HOME/.config/niri/noctalia.kdl"
noctalia_seed_hash='d9f03ed80131efa4e702771e92bbc933c5bdf0b2de5a405edf4c75a7cf338952'
if [[ ! -e "$noctalia_theme" && ! -L "$noctalia_theme" ]]; then
  echo "已不存在：$noctalia_theme"
elif [[ ! -f "$noctalia_theme" || -L "$noctalia_theme" ]]; then
  echo "不是普通文件或为符号链接，保留不动：$noctalia_theme"
  echo "  确认已移除 Noctalia 的 niri 模板后可手动清理：rm -f ~/.config/niri/noctalia.kdl && rmdir ~/.config/niri"
elif checksum=$(sha256sum -- "$noctalia_theme") && [[ "${checksum%% *}" == "$noctalia_seed_hash" ]]; then
  rm -- "$noctalia_theme"
  echo "已清理退役配置：$noctalia_theme"
else
  echo "内容与仓库种子不一致，保留不动：$noctalia_theme"
  echo "  这是 Noctalia 生成的运行时主题；先运行 tool/mycfg-post --apply 移除 Noctalia 的 niri 模板，再执行："
  echo "  rm -f ~/.config/niri/noctalia.kdl && rmdir ~/.config/niri"
fi

wants_link="$HOME/.config/systemd/user/graphical-session.target.wants/kanshi.service"
expected_wants_target="$HOME/.config/systemd/user/kanshi.service"
if [[ ! -e "$wants_link" && ! -L "$wants_link" ]]; then
  echo "已不存在：$wants_link"
elif [[ ! -L "$wants_link" ]]; then
  echo "不是符号链接，保留不动：$wants_link"
elif [[ "$(readlink -- "$wants_link" 2>/dev/null || true)" == "$expected_wants_target" ]]; then
  rm -- "$wants_link"
  echo "已清理 systemd wants 链接：$wants_link"
else
  echo "符号链接目标不匹配，保留不动：$wants_link"
fi

for dir in "$HOME/.config/niri" "$HOME/.config/kanshi" \
           "$HOME/.config/systemd/user/kanshi.service.d" \
           "$HOME/.config/systemd/user/niri-screenshare.service.d"; do
  if [[ -d "$dir" && ! -L "$dir" ]]; then
    rmdir -- "$dir" 2>/dev/null || true
  fi
done

cat <<'EOF'

文件清理完成。以下步骤需要手动执行（本迁移不会调用 sudo、pacman、systemctl 或 Noctalia）：
  1) systemctl --user daemon-reload
  2) tool/mycfg-post --apply
     验证 Noctalia 已移除 niri 模板后，如仍残留生成主题，可执行：
     rm -f ~/.config/niri/noctalia.kdl && rmdir ~/.config/niri
  3) 按顺序卸载退役软件包：
     yay -Rns niri-screenshare
     sudo pacman -Rns niri kanshi xwayland-satellite swaybg xdg-desktop-portal-wlr xdg-desktop-portal-gnome satty
     说明：xdg-desktop-portal-gnome 会连带移除 nautilus 及其独有依赖（文件管理器统一使用 Luciole）。
     注意：grim/slurp 不是退役包，而是 xdg-desktop-portal-hyprland Screenshot 后端的依赖
     （grim 必需，slurp 用于交互选区），必须保留；若曾被一并移除，请手动装回并重启 Portal：
       sudo pacman -S --needed grim slurp
       systemctl --user restart xdg-desktop-portal-hyprland.service xdg-desktop-portal.service
  4) 保留 /home/srk/Projects/niri 的构建依赖（rustup、base-devel、clang、lld 等）；不要运行 pacman -Rns $(pacman -Qdtq)。
EOF
