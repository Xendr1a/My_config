# Noctalia 桌面管理

面向 **Hyprland 0.57 (Lua)** 与 **Noctalia 5.8**（Niri / kanshi 已在 Phase 3 退役，历史配置见 [`archive/niri-kanshi/`](../archive/niri-kanshi/)）。面板使用 Noctalia 自带的颜色、控件和本地 Luau 插件 API；`mycfg-display` 的顶栏 widget、弹层和控制中心快捷块跟随 Noctalia 语言设置（`translations/en.json` + `translations/zh-Hans.json`，`noctalia.tr`），当前中文界面显示「显示器 / 方案 / 预览布局」等。

## 安装和启用

新安装先审核 `./install.sh` 的计划，然后运行 `./install.sh --apply`。清单会安装本地插件、顶栏配置和 `~/.local/bin/mycfg-desktop`。计划里的「MIME defaults」一行会列出首次安装要补的缺失键，`--apply` 才写入；已有用户选择和其他 MIME 组保持不变。

- 顶栏左端默认是显示器 widget（`xendr1a/mycfg-desktop:displays-bar`，`[widget.desktop]` 指向它）：小图标 + 当前方案短名（悬停看连接数），点击/右键打开 `xendr1a/mycfg-desktop:displays` 弹层；它每 30 秒通过 `mycfg-display status` 刷新，面板操作后立即同步。插件 id 从旧 `mycfg/desktop` 更正为 `xendr1a/mycfg-desktop`（目录仍为 `noctalia/plugins/mycfg-desktop/`），否则 Noctalia 按 author/plugin 的目录规则无法启用。原有 `launcher` widget、Desktop 面板与 `open` 快捷键仍保留。控制中心的防休眠项使用 Noctalia 自带的开关和状态显示。

### 已有图形会话

`install.sh --apply` 只复制清单文件，结尾以计划模式运行 `tool/mycfg-post`，不会合并 Noctalia 运行态，也不会自动删除已退役的旧文件。升级时在 `./install.sh --apply` 后运行 `./tool/mycfg-migrate run --apply`：Phase 2 的 `migrations/20261217164000-prune-mycfg-desktop-legacy.sh` 清理与仓库退役版本哈希一致的 `kanshi_config.py` / `layout.py` 及对应旧字节码；Phase 3 的 `migrations/20261217230000-retire-niri-kanshi.sh` 清理退役的 Niri/kanshi 配置、`niri-screenshare` Portal 路由、`screenshot-annotate` 与 systemd wants 链接，遇到用户修改或符号链接保留并提示。之后单独运行 `tool/mycfg-post --apply`：它在 Noctalia IPC 可用时通过 `tool/mycfg-noctalia-entry apply` 定向合并顶栏 `desktop` 入口、防休眠快捷项并从 `theme.templates.builtin_ids` 移除 `niri`，在 `${XDG_STATE_HOME:-$HOME/.local/state}/my_config/noctalia-entry/` 留下变更项备份；IPC 不可用时只打印后续命令，不覆盖运行态。

`install.sh --apply` 成功后把本次 checkout 的绝对路径写入 `${XDG_STATE_HOME:-$HOME/.local/state}/my_config/repo`（一行 `repo=...`，同目录临时文件原子替换）。已安装的 `mycfg-desktop` 和 Noctalia 面板按同一顺序定位：`MYCONFIG_REPO` 显式覆盖 → 从 checkout 直接运行 helper 时的当前检出 → 安装记录 → 旧安装兼容的 `~/Projects/dotfiles`。维护页的 Workspace 显示实际写入目标、来源和安装记录路径。

## 三页的行为

- **顶栏显示器 widget + 弹层（主入口）**：按方向 B 做成 Noctalia 原生检查器风格的双栏紧凑弹层（约 440px）：左栏布局画布 + 方案缩略切换，右栏当前屏的分辨率/刷新率/旋转/缩放/启停，镜像/VRR/X-Y 折叠在 `更多设置`；支持拖拽/点选相对位置、方案预览与应用、20s 确认倒计时（独立 watcher 超时回滚）、保存/删除方案；全部通过 `mycfg-display apply --preview` / `apply-layout --json --preview` / `confirm` / `cancel` 复用现有引擎。弹层也可以通过 `noctalia msg plugin xendr1a/mycfg-desktop:displays all <refresh|page|apply-profile|preview-layout|confirm|cancel> [payload]` 脚本化驱动。界面文案在 `translations/{en,zh-Hans}.json`（中文兜底/跟随 Noctalia 当前语言）；旧 Desktop 面板保留原有英文文案。
- **控制中心主页快捷块（`xendr1a/mycfg-desktop:displays-shortcut`）**：Noctalia 5.8 的控制中心主页只有固定卡片（用户/媒体/时间天气），没有插件自定义卡片或 slot；唯一官方扩展点是 `[[shortcut]]` 快捷块（icon + 动态 label，最多 6 格、不可放迷你布局预览）。本仓库把 `noctalia/config.toml` 的 `control_center.shortcuts` 最后一个 `power_profile` 槽换成 `xendr1a/mycfg-desktop:displays-shortcut`：显示动态图标 + 「自定义 · 2 屏」类标签（跟随当前布局/连接数），点击打开 `xendr1a/mycfg-desktop:displays` 弹层；保持低对比度（不激活高亮）。若要从控制中心改成其他快捷块，在 Noctalia「设置 → 控制中心 → 主页」或 `noctalia/config.toml` 调整；真正的控制中心小卡/迷你布局需要 Noctalia 上游新增扩展点，不 fork 核心。
- **Desktop 面板（保留）** 的 Display 页通过 `mycfg-display` 读取实时输出与当前工作区布局，提供简化一键切换；热插拔由 `hyprland.start` 启动的 `mycfg-display daemon` 监听 socket2 事件负责。
- **Integration** 顶部提供「Theme settings」按钮打开 Noctalia 外观设置，并只读展示 `xdg-desktop-portal/hyprland-portals.conf` 的路由配置、已安装的 `.portal` 提供者、运行时 D-Bus 实际导出的接口与 `xdg-desktop-portal` 守护进程运行状态（当前 Hyprland 路由使用 Hyprland / GTK / Luciole）。`portal-status` 对运行中的后端做 D-Bus introspection，避免静态 `.portal` 声明把缺失的 Screenshot 后端误报为可用；Screenshot 还核对 `grim`/`slurp` 可用性与后端导出状态。下方「Default applications」保留完整 MIME 默认应用选择（PDF、PNG、纯文本、网页链接与 HTML、目录和邮件），沿用单键更新与 `xdg-mime` 复核。
- **Maintenance** 显示 Workspace 绑定目标与来源，运行 `tools/check-sync.sh`、`tool/mycfg-pkgs check`、`tool/mycfg-migrate list`，并展示 `hypr/monitors.lua` 与 `xdg-desktop-portal/hyprland-portals.conf` 的实机/仓库差异。

## 一键切换显示方案

按 **Win+P**（`Mod+P`）或运行 `mycfg-desktop display-cycle` / `mycfg-display cycle`，在当前连接可用的方案间循环；也可运行 `mycfg-desktop display-switch <profile>` / `mycfg-display apply <profile>` 直接切换。Win+Shift+P 仍用于熄屏。方案定义与热插拔策略在 `~/.config/mycfg-display/profiles.json`（内置 `laptop` / `external` / `extend` / `mirror` / `custom`，可新增自定义名称与保存布局）；Noctalia 顶栏弹层与预览回滚见 [`mycfg-display.md`](mycfg-display.md)。

## 终端命令

```shell
mycfg-desktop open display                   # display / integration / maintenance
mycfg-desktop display-status
mycfg-desktop display-cycle
mycfg-desktop display-switch extend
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
