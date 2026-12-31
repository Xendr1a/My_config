# My_config Niri 多显示器管理（mycfg-display）

面向 **Niri 26.12 + Wayland** 的显示器管理与持久化工具。只在 Niri 会话里操作 `niri msg` 和 `~/.config/niri/*.kdl`；Hyprland 显示档位仍由 [`hypr/monitors.lua`](../hypr/monitors.lua) 与 `mycfg-desktop` 管理，两者互不替换。

> 说明：仓库在 PR #15 同步上游后已归档 niri/kanshi（见 [`archive/niri-kanshi/`](../archive/niri-kanshi/)）。本工具是新的 Niri 多显示器实现：保留 Niri 配置文件不动，新增独立命令、布局档案、热插拔服务与快捷键片段。

## 文件

| 仓库路径 | 安装位置 | 说明 |
| --- | --- | --- |
| `local/bin/mycfg-display` | `~/.local/bin/mycfg-display` | CLI 入口 |
| `local/lib/mycfg-display/` | `~/.local/lib/mycfg-display/` | `backend.py`（Niri IPC）、`profiles.py`（布局档位与安全回滚）、`layout.py`（outputs.kdl 校验/备份/写入）、`hotplug.py`（热插拔守护）、`cli.py` |
| `local/share/mycfg-display/profiles.json` | `~/.config/mycfg-display/profiles.json` | 布局档位与热插拔策略；已存在时安装不覆盖（`state`） |
| `niri/display-keys.kdl` | `~/.config/niri/display-keys.kdl` | 快捷键片段，被 `~/.config/niri/config.kdl` 的 `include "display-keys.kdl" optional=true` 引入 |
| `systemd/user/mycfg-display.service` | `~/.config/systemd/user/mycfg-display.service` | Niri 会话热插拔守护 |

`~/.config/niri/outputs.kdl` 仍由工具按实时状态生成（`include "outputs.kdl"` 保持原样）；`~/.config/niri/config.kdl` 不由本工具覆盖。

## 安装

```shell
./install.sh --apply
mycfg-display install-config      # 在 config.kdl 末尾追加 include display-keys.kdl optional=true（带备份与 niri validate 校验）
niri validate
```

`install-config` 会先备份为 `config.kdl.bak-display-<时间>`，校验候选文件通过后原子替换；已存在 include 时为幂等 no-op。`install.sh --apply` 只复制清单文件，不写 `~/.config/niri/config.kdl`，也不启用 systemd 服务；按下方说明手动启用。

## 布局档位

定义在 `~/.config/mycfg-display/profiles.json`，默认：

| 档位 | 行为 |
| --- | --- |
| `laptop`（仅内屏） | 启用内置屏（`eDP-*`/`LVDS-*`/`DSI-*`），关闭外接屏；单屏归位 `(0,0)` |
| `external`（仅外接屏） | 先点亮外接屏并确认状态，再关闭内置屏；无外接屏时拒绝执行，不会关掉内屏 |
| `extend`（扩展桌面） | 外接屏按逻辑宽度依次排在左侧，内置屏放在最右；先启用再排列，最后焦点给外接屏 |
| `mirror`（镜像） | **Niri 26.12 不支持输出镜像**：配置节点 `mirror` 报 `unexpected node`，合成器实现提示 `Mirroring is not yet supported`。档位保留但明确标记不可用，不伪造镜像 |
| `custom`（自定义布局） | 套用 `outputs.kdl` 里保存的布局（`mycfg-display save` / `restore` 的结果） |

可编辑项：

- `internal_ports`：内置屏端口前缀（默认 `["eDP-", "LVDS-", "DSI-"]`）。
- `overrides`：按角色或端口覆盖参数，例如 `{"external": {"scale": 1}, "HDMI-A-1": {"mode": "1920x1080@240", "vrr": true}}`。支持 `mode`、`scale`、`transform`、`vrr`。
- `hotplug`：`on_external_connected` / `on_external_disconnected`（默认 `external` / `laptop`）、`debounce_ms`（默认 800）、`fallback_poll_seconds`（默认 60，设 0 禁用兜底轮询）、`yield_to_noctalia_plugin`（默认 true）。

## 命令

所有命令输出 JSON（`{"ok": true, ...}`）；错误 `{"ok": false, "error": "..."}` 且退出码 1。

```shell
mycfg-display status                  # 当前输出、内外屏集合、活动档位、已保存布局
mycfg-display profiles                # 各档位是否可用及原因（mirror 会列出不可用原因）
mycfg-display apply extend            # 应用布局；默认同时校验并保存 outputs.kdl
mycfg-display apply external --no-save   # 仅本次会话生效
mycfg-display apply extend --dry-run  # 只列出动作，不改任何东西
mycfg-display cycle                   # 在 laptop → external → extend 间循环（跳过不可用）
mycfg-display set HDMI-A-1 mode 1920x1080@240
mycfg-display set HDMI-A-1 scale 1.25
mycfg-display set HDMI-A-1 transform 90
mycfg-display set HDMI-A-1 position 0 0
mycfg-display set HDMI-A-1 vrr off
mycfg-display set HDMI-A-1 off        # 拒绝关闭最后一块点亮的屏幕
mycfg-display save                    # 把当前实时状态存为 outputs.kdl（超初版后写 .bak）
mycfg-display restore                 # 把已保存 outputs.kdl 套用到当前会话
mycfg-display restore --backup        # 从 outputs.kdl.bak 恢复
mycfg-display daemon --once           # 只按热插拔策略检查一次
mycfg-display doctor                  # 诊断：IPC、配置校验、include、outputs.kdl、服务冲突
mycfg-display install-config          # 给 config.kdl 加 display-keys include
```

`set`/`apply` 参数校验：`mode` 必须存在于该输出的 `modes` 列表，`scale` 只允许 ≥ 1（避免 Electron/QQ 在缩放 <1 下按错误逻辑尺寸渲染），`vrr` 需输出支持；`niri msg output` 在最后一块屏 `off`、不支持的模式、disabled 输出上都会静默返回 0，因此每次修改后都会回读 `niri msg --json outputs` 校验，不信任退出码。

## 快捷键（`niri/display-keys.kdl`）

| 按键 | 命令 |
| --- | --- |
| `Mod+P` | `mycfg-display cycle` |
| `Mod+Shift+1` | `apply laptop` |
| `Mod+Shift+2` | `apply external` |
| `Mod+Shift+3` | `apply extend` |
| `Mod+Shift+4` | `apply custom` |

原有快捷键（含 `Mod+Shift+M` 的 `solo-display`）保持不变；`display-keys.kdl` 通过 `include` 合并，不修改 `config.kdl` 内的 `binds {}`。

## 热插拔服务

```shell
systemctl --user daemon-reload
systemctl --user enable --now mycfg-display.service
journalctl --user -u mycfg-display.service -f
```

- 触发方式：`udevadm monitor --subsystem-match=drm --property` 的 `HOTPLUG=1`（主要）+ `niri msg --json event-stream` 的 `ConfigLoaded`/输出事件 + 默认 60 秒低频兜底。**没有 2 秒轮询**（niri-internal-off 的 0.6% CPU 问题不复用）。
- 防抖：`debounce_ms`（默认 800ms），事件合并后才动作。策略只在“连接的外接屏集合变化”时执行；同一外接屏集合下手动切到别的布局不会被守护抢回。
- 安全：先启用目标输出并确认点亮，才关闭其它输出；任何 niri 输出永远至少保留一块点亮；应用失败自动按应用前快照回滚（重新点亮原输出、恢复模式/缩放/旋转/位置）；`outputs.kdl` 写入前先 `niri validate --config <候选>`，失败保留旧文件并回滚运行时；从不把 `off` 写入 `outputs.kdl`。
- 冲突保护：检测到 Noctalia 插件 `xendr1a/niri-displays` 已启用时守护直接退出（`yield_to_noctalia_plugin: true`），避免两个控制器同时开关屏/写 `outputs.kdl`。要用本守护就先在 Noctalia 设置里停用该插件（或用 `--ignore-plugin` 显式接管）；只用插件面板时不必启用本服务。
- 非 Niri 会话（例如 Hyprland 会话）启动时检测不到 `NIRI_SOCKET` 会直接退出 0，不会常驻或重启循环。
- 日志：`journalctl --user -u mycfg-display.service` 与 `~/.local/state/mycfg-display/display.log`（超过 1MB 轮转为 `.log.1`）。状态：`~/.local/state/mycfg-display/hotplug-state.json`。

## 持久化格式与回滚

- `~/.config/niri/outputs.kdl` 写入头标记 `mycfg-display`；已存在的 `xendr1a/niri-displays` 生成文件可接管（先备份为 `outputs.kdl.bak`）。手写文件默认拒绝覆盖（`--force` 才覆盖）。
- 写入流程：读旧文件（确认归属）→ 从实时快照渲染 → 同目录临时文件 `niri validate --config` → 校验期间文件被外部改动则放弃 → 旧文件写 `.bak` → 原子 rename。
- 未点亮/已断开的输出块保留之前保存的参数，`off` 永不写入；开机焦点块排序为“主屏优先、内置屏兜底”。
- 手动回滚：
  - 运行时：`mycfg-display restore --backup` 或 `niri msg output <port> on`。
  - 文件：`cp ~/.config/niri/outputs.kdl.bak ~/.config/niri/outputs.kdl && niri validate`。
  - `config.kdl`：`cp ~/.config/niri/config.kdl.bak-display-<时间> ~/.config/niri/config.kdl && niri validate`。

## 依赖

仅用系统已有 Python 3 标准库、`niri`、`udevadm`（systemd 自带）；未引入新软件包。GUI 复用已有的 Noctalia 插件 `xendr1a/niri-displays`（面板/可视化排列），本工具提供 CLI、档位、持久化校验回滚与热插拔守护；两者二选一作为控制器。

## 与上游历史实现的关系

- `niri-internal-off`：复用其 `NIRI_SOCKET` 查找（systemd service 环境）、sysfs 诊断、`--dry-run`/`--once` 思路；弃用其 2 秒轮询与只切内屏的单一逻辑。
- `niri-auto-edp`：复用 `udevadm monitor --subsystem-match=drm` 热插拔触发；弃用固定 `sleep 1.5` 盲睡与无状态开关内屏。
- `niri-kanshi`：退役不恢复；kanshi 的单守护 + 档位思路改为 Niri 原生 IPC + profile JSON + systemd 服务。

## 已知限制与验证状态

- **镜像（Mirror）未实现**：Niri 26.12 不支持输出镜像，工具明确报告不可用，不提供假镜像。
- 真实多显示器热插拔硬件未在本环境验证（测试使用模拟 niri 状态 + 真实 `niri validate`；Niri 会话未运行）。已实现并在测试中覆盖：布局档位、模式/缩放校验、outputs.kdl 校验回滚、备份、插拔状态机（--once）、错误恢复。
- `extend` 排列为“外接屏左→右依次排列，内置屏最右”；自定义相对位置请用 `set position` 后 `save`，再用 `custom` 档位套用。
- 单屏布局会把唯一输出归位 `(0,0)`；旋转/缩放改变逻辑尺寸后用 `extend` 会自动重新贴边。
