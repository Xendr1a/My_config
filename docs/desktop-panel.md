# Noctalia 桌面管理

面向 **Hyprland 0.57 (Lua)** 与 **Noctalia 5.8**（Niri / kanshi 已在 Phase 3 退役，历史配置见 [`archive/niri-kanshi/`](../archive/niri-kanshi/)）。面板使用 Noctalia 自带的颜色、控件和本地 Luau 插件 API，界面文字为英文（Desktop / Display / Integration / Maintenance）。

## 安装和启用

新安装先审核 `./install.sh` 的计划，然后运行 `./install.sh --apply`。清单会安装本地插件、顶栏配置和 `~/.local/bin/mycfg-desktop`。计划里的「MIME defaults」一行会列出首次安装要补的缺失键，`--apply` 才写入；已有用户选择和其他 MIME 组保持不变。

顶栏左端的 Arch 图标（`/usr/share/pixmaps/archlinux-logo.png`，由 `filesystem` 包提供）每 2 秒通过 `hyprctl monitors all -j` 刷新一次悬停提示，显示当前 Hyprland 显示档位（例如 `External DP-1`、`Dual DP-1`、`Built-in eDP-1`）。单击图标打开居中的独立面板；用 Escape、面板右上角关闭按钮或点击外部关闭。控制中心的防休眠项使用 Noctalia 自带的开关和状态显示。

### 已有图形会话

`install.sh --apply` 只复制清单文件，结尾以计划模式运行 `tool/mycfg-post`，不会合并 Noctalia 运行态，也不会自动删除已退役的旧文件。升级时在 `./install.sh --apply` 后运行 `./tool/mycfg-migrate run --apply`：Phase 2 的 `migrations/20261217164000-prune-mycfg-desktop-legacy.sh` 清理与仓库退役版本哈希一致的 `kanshi_config.py` / `layout.py` 及对应旧字节码；Phase 3 的 `migrations/20261217230000-retire-niri-kanshi.sh` 清理退役的 Niri/kanshi 配置、`niri-screenshare` Portal 路由、`screenshot-annotate` 与 systemd wants 链接，遇到用户修改或符号链接保留并提示。之后单独运行 `tool/mycfg-post --apply`：它在 Noctalia IPC 可用时通过 `tool/mycfg-noctalia-entry apply` 定向合并顶栏 `desktop` 入口、防休眠快捷项并从 `theme.templates.builtin_ids` 移除 `niri`，在 `${XDG_STATE_HOME:-$HOME/.local/state}/my_config/noctalia-entry/` 留下变更项备份；IPC 不可用时只打印后续命令，不覆盖运行态。

`install.sh --apply` 成功后把本次 checkout 的绝对路径写入 `${XDG_STATE_HOME:-$HOME/.local/state}/my_config/repo`（一行 `repo=...`，同目录临时文件原子替换）。已安装的 `mycfg-desktop` 和 Noctalia 面板按同一顺序定位：`MYCONFIG_REPO` 显式覆盖 → 从 checkout 直接运行 helper 时的当前检出 → 安装记录 → 旧安装兼容的 `~/Projects/dotfiles`。维护页的 Workspace 显示实际写入目标、来源和安装记录路径。

## 三页的行为

- **Display** 通过 `hyprctl monitors all -j` 与 `hyprctl activeworkspace -j` 读取实时输出、当前档位与当前工作区平铺布局（`scrolling` / `dwindle` / `master` / `monocle`）。下方为当前连接拓扑可用的档位提供一键切换按钮（调用 `mycfg-desktop display-switch <profile>` → `hyprctl eval 'require("monitors").apply("<profile>")'`）；显示档位完全由 Hyprland 原生 Lua 管理，不依赖外部显示配置守护进程。
- **Integration** 顶部提供「Theme settings」按钮打开 Noctalia 外观设置，并只读展示 `xdg-desktop-portal/hyprland-portals.conf` 的路由配置、已安装的 `.portal` 提供者、运行时 D-Bus 实际导出的接口与 `xdg-desktop-portal` 守护进程运行状态（当前 Hyprland 路由使用 Hyprland / GTK / Luciole）。`portal-status` 对运行中的后端做 D-Bus introspection，避免静态 `.portal` 声明把缺失的 Screenshot 后端误报为可用；Screenshot 还核对 `grim`/`slurp` 可用性与后端导出状态。下方「Default applications」保留完整 MIME 默认应用选择（PDF、PNG、纯文本、网页链接与 HTML、目录和邮件），沿用单键更新与 `xdg-mime` 复核。
- **Maintenance** 显示 Workspace 绑定目标与来源，运行 `tools/check-sync.sh`、`tool/mycfg-pkgs check`、`tool/mycfg-migrate list`，并展示 `hypr/monitors.lua` 与 `xdg-desktop-portal/hyprland-portals.conf` 的实机/仓库差异。

## 一键切换显示档位

按 **Win+P**（`Mod+P`）或运行 `mycfg-desktop display-cycle`，调用 `hyprctl eval 'require("monitors").cycle()'` 在当前拓扑的可用档位间循环；也可运行 `mycfg-desktop display-switch <profile>` 直接切换。Win+Shift+P 仍用于熄屏。

| 当前连接 | 登录和热插拔默认档位 | `Mod+P` 切换的另一个档位 |
| --- | --- | --- |
| 内屏和 DP-1 | `docked-dp1`，外屏独用 | `docked-dp1-dual`，外左内右 |
| 内屏和 DP-2 | `docked-dp2`，外左内右 | `docked-dp2-external`，外屏独用 |
| 只有内屏 | `mobile` | 只有 `mobile` 可用 |

## 终端命令

```shell
mycfg-desktop open display                   # display / integration / maintenance
mycfg-desktop display-status
mycfg-desktop display-cycle
mycfg-desktop display-switch docked-dp1-dual
mycfg-desktop portal-status
mycfg-desktop mime-status
mycfg-desktop mime-set REVISION text/plain APP.desktop
mycfg-desktop mime-defaults                  # 只预览首次安装要补的缺失键
mycfg-desktop mime-defaults --apply          # 只补缺失键，保留已有用户选择
mycfg-desktop maintenance
mycfg-desktop --help
```

命令以 JSON 返回结果（`mime-defaults --plain` 供 `install.sh` 输出可读文本）。`hyprland-portals.conf` 修改后如需立即生效，重启一次 Portal 前端：

```shell
systemctl --user restart xdg-desktop-portal
busctl --user list | grep -E 'hyprland|luciole'
```
