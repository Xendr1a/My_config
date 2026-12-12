# Noctalia 桌面管理

面向 Noctalia 5.6、kanshi 1.9 和 Niri 26.04。面板使用 Noctalia 自带的颜色、控件和本地 Luau 插件 API，界面文字为英文（Desktop / Display / Windows / Integration / Maintenance）。

## 安装和启用

新安装先审核 `./install.sh` 的计划，然后运行 `./install.sh --apply`。清单会安装本地插件、顶栏配置和 `~/.local/bin/mycfg-desktop`。计划里的「MIME defaults」一行会列出首次安装要补的缺失键，`--apply` 才写入；已有用户选择和其他 MIME 组保持不变。顶栏左端的 Arch 图标（`/usr/share/pixmaps/archlinux-logo.png`，由 `filesystem` 包提供）悬停可查看当前显示档位（内屏、外屏或双屏，例如「External DP-1」）。单击图标打开居中的独立面板，档位未知时也可以打开。用 Escape、面板右上角的关闭按钮或点击外部关闭。控制中心的防休眠项使用 Noctalia 自带的开关和状态显示。 [Omarchy 顶栏与面板](https://omarchy.org/manual/the-top-bar/) · [Noctalia 5.6 插件面板](https://docs.noctalia.dev/noctalia/v5.6.0/plugins/development/declarative-ui/#panel---declarative-panel-ui)

Noctalia 5.6 的控制中心侧栏只提供内置标签。插件入口可放在顶栏或 Home 快捷方块，本配置使用顶栏。 [侧栏标签](https://docs.noctalia.dev/noctalia/v5.6.0/control-center/#sidebar-tabs) · [插件入口类型](https://docs.noctalia.dev/noctalia/v5.6.0/plugins/development/manifest/#entries)

### 已有图形会话

从该会话的终端和部署用的 My_config checkout 操作。下面按清单的默认路径安装；自定义路径时使用会话实际读到的配置和插件目录。`install.sh --apply` 只复制清单文件，结尾以计划模式运行 `tool/mycfg-post`，不会合并 Noctalia 运行态。安装完成后单独运行 `tool/mycfg-post --apply`：它在 Noctalia IPC 可用时执行本节的定向合并，并在 `${XDG_STATE_HOME:-$HOME/.local/state}/my_config/noctalia-entry/` 留下变更项备份。IPC 不可用时安装和收尾都正常结束，只打印下面这段手工命令；不会整份覆盖运行态。需要手工操作时：

先核对本机的 `config.toml`。若有自定义声明，只合并仓库的 `[bar.default].start` 和防休眠快捷项变更。其余情况可用下面的命令直接更新清单管理的文件。

```shell
plugin_dir="$HOME/.local/share/noctalia/plugins/mycfg-desktop"
config_file="$HOME/.config/noctalia/config.toml"
backup_root="${XDG_STATE_HOME:-$HOME/.local/state}/my_config"
mkdir -p -- "$backup_root"
backup=$(mktemp -d "$backup_root/noctalia-entry.XXXXXX")
cp -a -- "$config_file" "$backup/config.toml"
cp -a -- "$plugin_dir" "$backup/plugin"
noctalia msg config-get plugins.enabled > "$backup/plugins.enabled.toml"
install -Dm644 -- noctalia/config.toml "$config_file"
cp -a -- noctalia/plugins/mycfg-desktop/. "$plugin_dir/"
noctalia msg config-reload
noctalia msg plugins enable mycfg/desktop
tool/mycfg-noctalia-entry apply "$backup/entry.json"
tool/mycfg-migrate list
noctalia msg config-get bar.default.start
noctalia msg config-get control_center.shortcuts
```

保留 `backup` 的路径供回退。工具通过 Noctalia IPC 读取生效配置，再单独保存 `bar.default.start` 和仍有旧组合入口的 `control_center.shortcuts`。入口使用命名组件 `desktop`（`[widget.desktop] type = "mycfg/desktop:launcher"`）；旧版直接写 `mycfg/desktop:launcher` 的入口会自动迁移。本机原有的 `sysmon`、`ram`、`media` 依次跟在新入口后。其他顶栏位置、壁纸、桌面组件及插件选择由原设置保留。重复执行工具会识别已合并的值，并保留首份备份。已手动配置独立的「桌面管理」控制中心快捷项时，它仍会打开同一面板。 [Noctalia 配置优先级](https://docs.noctalia.dev/noctalia/v5.6.0/configuration/) · [配置 IPC](https://docs.noctalia.dev/noctalia/v5.6.0/ipc/shell/)

本次迁移只清理与退役版本内容一致的 `caffeine.luau`，回退时从插件目录备份恢复。待办只有 `20261129120000-prune-noctalia-caffeine.sh` 时，运行 `tool/mycfg-migrate run --apply` 完成并记录迁移。若还有其他待办，也可单独运行 `MYCONFIG_REPO="$PWD" bash -euo pipefail migrations/20261129120000-prune-noctalia-caffeine.sh`。

恢复旧版前先核对安装文件是否有后续编辑。用原先的 `backup`、`config_file` 和 `plugin_dir` 执行回退。先恢复旧插件清单，然后恢复运行时值，最后恢复声明式配置。

```shell
cp -a -- "$backup/plugin/." "$plugin_dir/"
noctalia msg config-reload
if [ ! -f "$backup/entry.json" ] || tool/mycfg-noctalia-entry restore "$backup/entry.json"; then
  cp -aT -- "$backup/config.toml" "$config_file"
  noctalia msg config-reload
  migration_dir="${MYCONFIG_STATE_DIR:-${XDG_STATE_HOME:-$HOME/.local/state}/my_config/migrations}"
  rm -f -- "$migration_dir/20261129120000-prune-noctalia-caffeine.sh"
fi
```

工具只恢复两个设置中实际变更的项，发现同一项后来修改时会保留现值并报出键名。如果原先没有启用插件，再执行 `noctalia msg plugins disable mycfg/desktop`。单独停用新面板时，可在设置中移除顶栏「桌面管理」后禁用该插件。

`install.sh --apply` 成功后把本次 checkout 的绝对路径写入 `${XDG_STATE_HOME:-$HOME/.local/state}/my_config/repo`（一行 `repo=...`，同目录临时文件原子替换）。已安装的 `mycfg-desktop` 和 Noctalia 面板按同一顺序定位：`MYCONFIG_REPO` 显式覆盖 → 从 checkout 直接运行 helper 时的当前检出 → 安装记录 → 旧安装兼容的 `~/Projects/My_config`。换 checkout 后运行新路径的 `./install.sh --apply` 即可重绑；记录指向已移走的目录时命令会报错，不会改写到其他检出，也可设 `MYCONFIG_REPO` 单次指定。维护页的 Workspace 显示实际写入目标、来源和记录路径。显示、布局和 Portal 的实机路径沿用 `MANIFEST.tsv`。

## 四页的行为

- **Display** 读取 kanshi 的活动档位及 Niri 的实际模式、缩放、位置、旋转和 VRR。档位编辑写入已有的 `kanshi/config`，只改所选档位和连接器的参数。位置使用逻辑像素。已连接的屏幕使用 Niri 列出的同尺寸刷新率，离线屏幕使用配置中已有的同尺寸模式。每个档位必须保留一个启用输出，启用输出的位置不能重叠。
- **Windows** 管理新窗口的默认布局：新窗口模式（Tiled / Floating / Maximized / Fullscreen）、列对齐（Left / Center）、默认列宽（One third / Half / Two thirds / Full width）和是否总是居中单列。设置写入 `niri/mycfg-layout.kdl`，niri 会自动重载。四个值一次保存，使用 `layout-status` 的 revision 防止覆盖并发修改；受管块被手改时面板只读并提示从终端处理。Floating 模式让新窗口以屏幕居中浮动打开；Fullscreen 让新窗口直接全屏（`Mod+Shift+F` 退出）。「Restore previous」可撤销最近一次保存。
- **Integration** 显示 niri 的 Portal 配置顺序，预选顺序中已安装的第一个后端。文件选择默认 `luciole;gtk;`（Luciole 优先，GTK 后备），屏幕共享保持 `niri;gnome;`；两个接口分别保存，单项保存会替换该接口的顺序。屏幕共享提供「Niri first, GNOME fallback」（`niri;gnome;`）和「GNOME only」（`gnome;`）两个预设；一次选择写入完整顺序，缺少候选的预设不可选。旧的单值 `niri;` 也能通过预设显式恢复为 `niri;gnome;`。手写顺序保持到明确选预设为止，此时完整顺序会被预设替换；GNOME 是启动时后备和手动退路。保存后等 Portal 前端下次启动，正在使用的对话框或共享可以正常结束。面板显示配置顺序、候选可用性和待生效状态，提供可见的活动请求和共享线索；前端启动时间可用时，显示它与配置写入的先后。实际交互由发起请求的应用验证。默认应用页显示 PDF、PNG、纯文本、网页链接与 HTML、目录和邮件的实际默认可选项。网页组一次写入 `text/html`、`x-scheme-handler/http`、`x-scheme-handler/https`，不会拆成三个互相冲突的选择；候选必须同时声明这三个键。首次安装只补用户文件里缺失的 MIME 键，已有选择保留（包括本机 Thunderbird 生成的 `userapp-*` 邮件句柄）；空环境用可移植的 `org.mozilla.Thunderbird.desktop`，目录用 `dev.noctalia.luciole.desktop`，网页用已记录在 `packages/foreign.txt` 的 `google-chrome.desktop`。写入沿用单键更新和 `xdg-mime` 复核，不整份覆盖 `mimeapps.list`；桌面特定的 `*-mimeapps.list` 存在时优先写该文件。已有用户的 `XDG_CONFIG_HOME` 及 `XDG_DATA_HOME/applications` 下当前桌面的、通用的 `mimeapps.list` 和旧 `defaults.list` 显式默认都会保留；系统关联和 `mimeinfo.cache` 不算用户显式选择，仍可被预设补齐。未设置 `XDG_CURRENT_DESKTOP`（TTY/无图形会话）时只读写通用 `mimeapps.list`，不猜 niri，也不改当前桌面专属文件；图形会话按实际桌面上下文选择目标、保护已有键并用同一上下文校验。`Mod+E` 由 niri 直接启动 `luciole`，`Mod+E` 之外的目录默认交给 `dev.noctalia.luciole.desktop`。`environment.d/gtk-portal.conf` 设置 `GTK_USE_PORTAL=1` 和 `GDK_DEBUG=portals`，让 GTK3（含 Chrome、Firefox、Electron）和 GTK4 应用都使用 Portal 的文件对话框；这些变量在重新登录后生效。`local/share/dbus-1/services/org.freedesktop.FileManager1.service` 让 `org.freedesktop.FileManager1` 交给 Luciole。「Theme settings」打开 Noctalia 自带设置。 [屏幕共享验收与回退](screencast-acceptance.md) · [Portal 路由规则](https://flatpak.github.io/xdg-desktop-portal/docs/portals.conf.html)
- **Maintenance** 先显示 Workspace 的实际写入目标、来源和安装记录路径，再运行现有同步、软件包和待迁移检查，显示漂移条目及显示、布局、Portal 的文件差异。记录指向的工作区不可读时只报这一项，不会改动其他检出。这里的回退入口会打开对应页，供你查看状态和确认回退。

## 一键切换显示档位

按 **Win+P**（Niri 的 `Mod+P`）或运行 `mycfg-desktop display-cycle`，按 `kanshi/config` 中的顺序切换到下一个可用档位，末尾会回到开头。档位必须覆盖当前连接的全部输出，包括连着但已关闭的内屏，并且启用的输出必须支持所配模式。Win+Shift+P 仍用于熄屏。

| 当前连接 | 登录和热插拔默认档位 | Win+P 切换的另一个档位 |
| --- | --- | --- |
| 内屏和 DP-1 | `docked-dp1`，外屏独用 | `docked-dp1-dual`，外左内右 |
| 内屏和 DP-2 | `docked-dp2`，外左内右 | `docked-dp2-external`，外屏独用 |
| 只有内屏 | `mobile` | 只有 `mobile` 可用 |

快捷键直接应用并核对 Niri 的实际参数。验证通过后自动保留，显示参数文件保持原样。验证失败或调用中断时沿用自动回退。要撤销最近一次切换，打开显示页并点「恢复上一份」，在 20 秒内确认。已有待确认的预览时，先保留或回退。没有适用档位时，命令返回错误，保留现有配置。顶栏每两秒查询一次 kanshi，档位变化时更新图标和悬停提示。

从仅有桌面管理面板的版本升级到 Win+P 时，更新 `kanshi/config`、`niri/config.kdl`、`local/bin/mycfg-desktop`、`local/lib/mycfg-desktop/{display,kanshi_config}.py` 和 `noctalia/plugins/mycfg-desktop/launcher.luau`。安装路径见 `MANIFEST.tsv`。更新完毕后运行 `kanshictl reload` 让新增档位生效。Noctalia 会热更新 `launcher.luau`。 [Noctalia 5.6 插件热更新](https://docs.noctalia.dev/noctalia/v5.6.0/plugins/development/workflow/)

升级到含窗口布局和 Luciole 文件选择器的版本时，额外更新 `niri/mycfg-layout.kdl`、`local/lib/mycfg-desktop/{layout,integration}.py`、`environment.d/gtk-portal.conf`、`local/share/dbus-1/services/org.freedesktop.FileManager1.service` 和整个 `noctalia/plugins/mycfg-desktop/`。`niri/config.kdl` 里的 `include "./mycfg-layout.kdl"` 是布局生效的入口。环境变量要重新登录后生效；Portal 前端也要重启（见下）。

### 从已启用 Win+P 的版本更新顶栏图标

已部署 `443ee6b` 时，只需备份并替换 `launcher.luau`。从部署用的 My_config checkout 执行，插件使用自定义目录时请换成实际路径。

```shell
launcher="${XDG_DATA_HOME:-$HOME/.local/share}/noctalia/plugins/mycfg-desktop/launcher.luau"
backup_root="${XDG_STATE_HOME:-$HOME/.local/state}/my_config"
mkdir -p -- "$backup_root" &&
  launcher_backup=$(mktemp "$backup_root/noctalia-launcher.XXXXXX.luau") &&
  cp -- "$launcher" "$launcher_backup" &&
  printf '回退备份 %s\n' "$launcher_backup" &&
  cp -- noctalia/plugins/mycfg-desktop/launcher.luau "$launcher"
```

Noctalia 会自动热加载脚本。若图标未更新，运行 `noctalia msg config-reload` 后再看。保留备份路径。回退时先核对脚本是否有后续编辑，再用 `cp -- "$launcher_backup" "$launcher"` 恢复并检查顶栏。部署后用 Win+P 在实机档位间切换，核对图标、悬停档位和原有顶栏部件的位置，再单击图标确认独立面板可打开。

## 终端和回退

```shell
mycfg-desktop open windows           # display / windows / integration / maintenance
mycfg-desktop display-status
mycfg-desktop display-cycle
mycfg-desktop layout-status
mycfg-desktop layout-set REVISION mode=floating align=center width=half center-single=on
mycfg-desktop layout-restore REVISION
mycfg-desktop portal-status
mycfg-desktop mime-status
mycfg-desktop mime-defaults            # 只预览首次安装要补的缺失键
mycfg-desktop mime-defaults --apply    # 只补缺失键，保留已有用户选择
mycfg-desktop maintenance
mycfg-desktop --help
```

命令以 JSON 返回结果。修改时使用对应 `*-status` 的 `revision`，例如 `mycfg-desktop display-apply REVISION mobile eDP-1 on 60002 1.25 --position=0,0`。刷新率单位为毫赫兹。预览会让现有 kanshi 重载实机文件，并核对 Niri 实际参数。默认 20 秒内可用 `display-confirm ID` 保留并同步回仓库，或用 `display-cancel ID` 回退。`ID` 取自预览结果，也可从 `display-status` 查看。取消、超时和应用失败会恢复文件并重载 kanshi。一次性 systemd 用户定时器独立于面板运行。「恢复上一份」或 `display-restore REVISION` 同样先预览。

`portal-set REVISION FileChooser luciole` 或 `portal-set REVISION ScreenCast niri` 保存一个接口，`portal-restore REVISION` 回退最近一次保存。屏幕共享也可以用 `portal-set REVISION ScreenCast niri-priority` 保存 `niri;gnome;` 完整顺序，或用 `ScreenCast gnome-only` 保存 `gnome;`；后端名仍可作为单值写入。判断生效时以新启动的 Portal 和应用的实际对话框或共享结果为准。`layout-set` 一次接收多个 `key=value`，例如 `mode=tiled|floating|maximized|fullscreen`、`align=left|center`、`width=third|half|two-thirds|full`、`center-single=on|off`。`mime-set REVISION text/plain APP.desktop` 保存一个默认应用，随后用 `xdg-mime` 核对。

### Luciole 文件选择器

Portal 前端只在启动时读取 `niri-portals.conf`，改完路由后要重启一次：

```shell
systemctl --user restart xdg-desktop-portal
busctl --user list | grep luciole   # 有 org.freedesktop.impl.portal.desktop.luciole
```

`environment.d/gtk-portal.conf` 让 GTK3/GTK4 应用优先使用 Portal；变量在重新登录后对新启动的应用生效。Chrome、Firefox、Electron 也经由 GTK3 跟随。若应用仍弹出旧对话框，先确认它是在重新登录后启动的。`luciole` 本身也可以用 `luciole ~/Downloads` 直接打开指定目录。`local/share/dbus-1/services/org.freedesktop.FileManager1.service` 把「在文件管理器中显示」一类请求交给 Luciole；写入后下次会话生效。

遇到并发改动，维护页会显示实机与仓库的差异。先核对两边并合并到所需版本，再刷新面板。自动回退冲突时错误消息附有恢复记录路径，原始和预览内容保存在 `${XDG_STATE_HOME:-$HOME/.local/state}/my_config/desktop/`。
