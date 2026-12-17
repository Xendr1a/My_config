# Niri / kanshi 退役留档（2026-12-17，Phase 3）

**退役原因**：当前桌面完全运行在 **Hyprland 0.57 (Lua) + uwsm + Noctalia 5.8** 上；Niri 会话、kanshi 显示档位、`niri-screenshare` Portal 路由和 `satty` 截图标注已由 Hyprland 原生 XWayland、`hypr/monitors.lua`、`xdg-desktop-portal/hyprland-portals.conf` 与 Noctalia 5.8 内置截图替代。对应文件从 `MANIFEST.tsv` 移除并归档，本目录不参与部署。

**对应迁移**：`migrations/20261217230000-retire-niri-kanshi.sh`（按 SHA-256 清理实机上的同名文件、kanshi wants 符号链接和空目录；只打印后续手动命令）。

## 退役配置

| 原仓库路径 | 原安装路径 | SHA-256 | 归档位置 |
|---|---|---|---|
| `niri/config.kdl` | `~/.config/niri/config.kdl` | `8d84d4b2fbdbb8c212fe12f8bb1ab49b8127180fe28e3ab37629f3d110ddb2f6` | `niri/config.kdl` |
| `niri/mycfg-layout.kdl` | `~/.config/niri/mycfg-layout.kdl` | `e2c48d2c46a5b6e0818a2864e5dcc1163f9db56a5f5dd3fb8910b45a47486a42` | `niri/mycfg-layout.kdl` |
| `niri/noctalia.kdl` | `~/.config/niri/noctalia.kdl` | `d9f03ed80131efa4e702771e92bbc933c5bdf0b2de5a405edf4c75a7cf338952` | `niri/noctalia.kdl` |
| `xdg-desktop-portal/niri-portals.conf` | `~/.config/xdg-desktop-portal/niri-portals.conf` | `f3cbe45c54b3e96677d8c159e095c29974ede9a26107ec516d6bc20db76c49e0` | `xdg-desktop-portal/niri-portals.conf` |
| `kanshi/config` | `~/.config/kanshi/config` | `10b2c5c268b4eeb57ab4a2f73fc310ab80d52f2a47524f445959225ebf7eb99d` | `kanshi/config` |
| `local/bin/screenshot-annotate` | `~/.local/bin/screenshot-annotate` | `7b44295b7e4baba5f3a6fef7f920acf3e993d39a18297b5478ca880419807673` | `local/bin/screenshot-annotate` |
| `systemd/user/kanshi.service` | `~/.config/systemd/user/kanshi.service` | `4528139e4e3261ce58d5be411ffb1888e3fbee657934824dcada43cb27843d33` | `systemd/user/kanshi.service` |
| `systemd/user/kanshi.service.d/10-not-hyprland.conf` | `~/.config/systemd/user/kanshi.service.d/10-not-hyprland.conf` | `1c19aaef097ff09c59d455711d9352883f7c7dbd9e61f35157fb01083d8e372d` | `systemd/user/kanshi.service.d/10-not-hyprland.conf` |
| `systemd/user/niri-screenshare.service.d/10-mycfg-no-portal-config.conf` | `~/.config/systemd/user/niri-screenshare.service.d/10-mycfg-no-portal-config.conf` | `f708e6b9923b2263ac7b1b52ee0736c5fb7465815c9d031d0afd01cd83d3fb1f` | `systemd/user/niri-screenshare.service.d/10-mycfg-no-portal-config.conf` |

## 关联历史文档与测试

| 原仓库路径 | SHA-256 | 说明 |
|---|---|---|
| `docs/screencast-acceptance.md` | `1af39bba14493699696b820d8c6a3f3573d811502d92c61b4e7c051652d8e39a` | 2026-11-29 在 Niri 26.04 上的 Niri/GNOME/wlr 屏幕共享验收记录，已归档为 `docs/screencast-acceptance.md` |
| `test/cases/80-capture.sh` | `852a82df544ff3202a0abac6eb437025c755bc2ea346c4b5a0a0ae96ad55b9f2` | 旧 `screenshot-annotate` / Niri 绑定检查，已归档为 `tests/80-capture.sh` |
| `test/cases/85-capture-flow.sh` | `8dd72ad8c0f866976c763a002f9cfcac0d27b82ccb2267f33312b08e24f6d2c9` | 旧 `screenshot-annotate` 端到端测试，已归档为 `tests/85-capture-flow.sh` |

`niri/noctalia.kdl` 是 Noctalia 生成的运行时主题种子；实机漂移版本由迁移保留并提示在移除 Noctalia `niri` 模板后手动清理。`~/.config/xdg-desktop-portal/portals.conf` 由 `niri-screenshare` 自动生成（内容 `[preferred]` + `ScreenCast=niri`，SHA-256 `42de0a82b3daa4eb1659063fc0ed0428b63f5c3e656935ced967a02296aa211f`），不在仓库中，由同一迁移按哈希删除。

旧 `packages/` 条目对应的软件包（`niri-screenshare`、`niri`、`kanshi`、`xwayland-satellite`、`swaybg`、`xdg-desktop-portal-wlr`、`xdg-desktop-portal-gnome`、`satty`，以及随 wlr 移除的 `grim`/`slurp` 和随 gnome 移除的 `nautilus`）由用户按迁移打印的命令手动卸载。
