# mycfg-display — Hyprland 多显示器管理

面向 **Arch Linux + Hyprland 0.57（Lua 配置）+ Wayland** 的多显示器管理工具，集成在 `Xendr1a/My_config` 中。它取代了原先硬编码在 `hypr/monitors.lua` 里的 DP-1/DP-2/eDP-1 档位与热插拔逻辑，改为**数据驱动的布局方案 + Noctalia 顶栏 widget/弹层面板 + 可回滚预览 + socket2 事件守护**；完整 GTK4 GUI 保留为高级/调试后备，旧的 `Mod+P`、`mycfg-desktop display-*` 与 Noctalia Desktop 面板保持可用。

## 架构与模块

| 模块 | 位置 | 职责 |
| --- | --- | --- |
| Display Discovery & Controller | `local/lib/mycfg-display/backend.py` | `hyprctl monitors all -j` 解析（含 `availableModes`、`mirrorOf`、`vrr`、`transform`、内置/外接）；`hl.monitor()` 运行时应用与结果回读校验；失败回滚快照 |
| Layout Engine | `local/lib/mycfg-display/layout.py` | 逻辑尺寸（物理/缩放/旋转）、拖拽吸附、重叠检测、Extend（外接在左、内置在右）与 Mirror 排列、布局校验 |
| Profile Manager | `local/lib/mycfg-display/profiles.py` | 方案解析（按 `kind` 而非方案名分派）、可用性、活动方案识别、保存/更新/删除/克隆、循环切换 |
| Config Manager | `local/lib/mycfg-display/config.py` | 路径、`profiles.json` 校验/原子写入/备份、导入导出、锁、`default-profiles.json` |
| Rollback Manager | `local/lib/mycfg-display/rollback.py` | 预览前快照、独立 watcher 进程倒计时、确认/取消、过期恢复、配置提交失败自动回滚 |
| Hotplug Monitor | `local/lib/mycfg-display/hotplug.py` | Hyprland `socket2` 事件（`monitoradded`/`monitorremoved` + v2、`configreloaded`）、防抖、低频兜底、电源/合盖策略、单实例锁 |
| Logger | `local/lib/mycfg-display/log.py` | `~/.local/state/mycfg-display/display.log`（1MB 轮转）、Noctalia 通知 |
| GUI | `local/lib/mycfg-display/gui.py` + `local/bin/mycfg-display-gui` | GTK4 + Libadwaita 暗色应用：Displays / Layouts / Profiles / Settings / About |
| CLI | `local/lib/mycfg-display/cli.py` + `local/bin/mycfg-display` | 状态、应用、循环、预览/确认/取消、方案 CRUD、导入导出、daemon、lid、doctor |

**技术选型**：日常入口是 **Noctalia 5.8 的声明式 `ui.*` 插件**（顶栏 `xendr1a/mycfg-desktop:displays-bar` widget + `xendr1a/mycfg-desktop:displays` 弹层面板），直接以主题 token 跟随 Noctalia 配色；后端/CLI/守护只用 Python 3 标准库，复用现有 `mycfg-display` 引擎，不新增依赖。独立 **GTK4/Libadwaita GUI**（`mycfg-display-gui`）作为高级后备（方案编辑、导出/导入、诊断），不再作为主界面。Hyprland 原生 `hyprctl` + `socket2`，Wayland 原生表面；与仓库现有 Python/`mycfg-desktop` 工具链一致，便于长期维护。`hyprctl keyword monitor` 在 0.57 Lua 配置下返回 `unknown request`，实测必须使用 `hyprctl eval 'hl.monitor({...})'`；并且必须显式发送 `disabled = false`、`transform = 0`、`mirror = ""` 才能清除旧的禁用/旋转/镜像状态（已实机验证）。

## 功能

- **显示器识别**：从 `hyprctl monitors all -j` 读取名称、厂商/型号、物理尺寸、连接/启用状态、分辨率、刷新率、缩放、坐标、旋转、VRR、镜像、支持的全部 `availableModes`；绝不硬编码端口名。
- **可视化布局编辑**：Displays 页画布按逻辑尺寸等比绘制显示器，拖拽移动并吸附到其它显示器边缘和 `(0,0)`；选中显示器后右侧面板调整分辨率、刷新率、缩放（0.5–4.0）、旋转（Normal/90/180/270/Flipped 等）、X/Y 坐标、镜像目标、VRR、启用/禁用；实时显示重叠/全关警告。Hyprland 没有"主显示器"配置，布局原点 `(0,0)` 以 origin 标记。
- **布局方案**：默认方案在 `~/.local/share/mycfg-display/default-profiles.json`（首次运行生成 `~/.config/mycfg-display/profiles.json`）：
  - `laptop`（`kind: internal-only`）：仅内置屏，输出归位 `(0,0)`；
  - `external`（`kind: external-only`）：仅外接屏，无外接屏时拒绝执行；
  - `extend`（`kind: extend`）：外接在左、内置在右按逻辑宽度贴边；
  - `mirror`（`kind: mirror`）：以主输出为源，其余输出 `mirror` 到它；
  - `custom`（`kind: fixed`）：自定义/保存的显式布局。
  - 方案名不再硬编码在核心逻辑：新建任意名称、任意 `kind` 的方案都能正确解析；每个方案可保存/编辑/删除/克隆、一键应用；支持 JSON 导入/导出。
- **预览与回滚**：
  1. 应用前读取并快照当前运行时布局；
  2. 通过 `hl.monitor()` 应用目标布局，逐项回读 `hyprctl monitors all -j` 校验；
  3. 预览时写入 `~/.local/state/mycfg-display/pending.json`，并启动**独立 watcher 进程**（`mycfg-display rollback-watch`）；GUI 只负责显示倒计时确认窗口；
  4. 点击确认才把方案/活动方案写入 `profiles.json` 并保留布局；点击取消、关闭窗口、超时或 GUI/主进程崩溃，watcher 都会恢复快照；若 watcher 也被杀，下一次启动 CLI/GUI/daemon 时 `recover_pending()` 会按过期状态恢复或重新拉起 watcher；
  5. 应用/保存/提交任何一步失败都会立即回滚运行时；至少保留一块点亮输出，禁止全关、禁止镜像链、禁止不支持的模式/刷新率、禁止重叠与非法缩放。
- **热插拔**：`mycfg-display daemon` 监听 Hyprland socket2 的 `monitoradded` / `monitorremoved`（含 v2）和 `configreloaded`；连接事件 300ms、断开事件 1500ms（保留原 My_config 对 DPMS HPD 瞬断的防抖）、重载 400ms 防抖，另加默认 60 秒低频兜底；只有在**物理外接屏集合变化**时按策略（默认接外接→`extend`，拔掉→`laptop`）切换；手动切换方案会更新记录，同一集合下不会被守护抢回；`configreloaded` 后重新套用当前方案；守护进程由 `hypr/hyprland.lua` 的 `hyprland.start` 以 `mycfg-display daemon --ensure` 拉起（单实例 flock）。
- **合盖策略**：原 `monitors.lua` 的合盖切换迁入 `mycfg-display lid close/open`：合盖切仅外接屏并记录原方案，开盖恢复；无外接屏交给 logind。
- **日志与诊断**：`~/.local/state/mycfg-display/display.log`、`mycfg-display doctor`（IPC/monitors/方案可用性/配置重叠/旧 Lua 冲突/configerrors/守护/待确认预览）、`journal` 无 `mycfg-display` 系统服务（由 Hyprland 启动）。

## 安装与接入

```shell
cd ~/system/My_config-x
bash install.sh              # 先看计划
bash install.sh --apply      # 写入清单（已有状态文件保留）
hyprctl reload               # 或重新登录；加载新的 hypr/monitors.lua 与 hyprland.lua
```

- `install.sh --apply` 会安装：
  - `local/bin/mycfg-display` → `~/.local/bin/mycfg-display`
  - `local/bin/mycfg-display-gui` → `~/.local/bin/mycfg-display-gui`
  - `local/lib/mycfg-display/` → `~/.local/lib/mycfg-display/`
  - `local/share/mycfg-display/default-profiles.json` → `~/.local/share/mycfg-display/default-profiles.json`
  - `local/share/applications/mycfg-display.desktop` → `~/.local/share/applications/mycfg-display.desktop`
  - `hypr/monitors.lua`、`hypr/hyprland.lua` 更新（新增 `mycfg-display daemon --ensure` 启动与合盖委托）
- `~/.config/mycfg-display/profiles.json` 是**运行态**（首次 `status`/GUI/守护启动时从种子生成，之后用户可编辑/保存方案；`install.sh` 不覆盖现有文件）。
- 不改 `~/.config/hypr/config` 中的其它文件；不再修改 `hyprland.conf` 里的 monitor 行；不触碰 Noctalia 的其它配置。旧 `monitors.lua` 的硬编码档位被精简为兜底规则与 CLI 转发，避免两个控制器重复开关显示器。

## 使用

**Noctalia（主入口，中文界面）**：
- 顶栏 `xendr1a/mycfg-desktop:displays-bar`：显示器图标 + 当前方案 + 连接数（如「自定义 · 2 屏」）；点击/右键打开中文弹层。
- 弹层 `xendr1a/mycfg-desktop:displays`：`显示器` 页（视觉布局、拖柄 DnD/方向按钮、分辨率/刷新率/缩放/旋转/镜像/VRR/启停/X-Y/预览布局）与 `方案` 页（内置/自定义方案缩略图、应用、删除、保存当前）；20s 倒计时条「保留此布局？N 秒后自动恢复 / 恢复原布局 / 保留布局」；底部「热插拔守护运行中 / 预览 / 高级设置」。文案通过 `translations/en.json` 与 `translations/zh-Hans.json` 由 `noctalia.tr` 跟随 Noctalia 语言。
- 控制中心主页：Noctalia 5.8 无插件卡片/slot 扩展点；使用官方 `[[shortcut]]` 扩展点 `xendr1a/mycfg-desktop:displays-shortcut`（快捷网格最多 6 格，已用其替换原 `power_profile` 槽）显示动态图标与「方案 · N 屏」标签，点击打开显示弹层。没有迷你布局预览（需 Noctalia 上游支持）。

```shell
mycfg-display-gui                              # 打开高级 GTK 设置界面（应用菜单里的 "Displays"；后备/调试）
mycfg-display-gui --page profiles              # 直接打开某一页：displays/layouts/profiles/settings/about
mycfg-display status                           # 实时输出、当前方案、守护、待确认预览
mycfg-display profiles                         # 所有方案的可用性/活动状态
mycfg-display apply extend                     # 立即应用并设为 active（无预览）
mycfg-display apply external --preview --timeout 20   # 预览，超时自动回滚；另开终端 confirm/cancel
mycfg-display cycle                            # 在可用方案间循环（Mod+P）
mycfg-display save work --label "Work"         # 保存当前实时布局为固定方案并设为 active
mycfg-display update work --label "Desk"       # 更新方案元数据/布局
mycfg-display delete work / clone work work2
mycfg-display export ~/displays.json && mycfg-display import ~/displays.json --merge
mycfg-display daemon --once                    # 按热插拔策略检查一次
mycfg-display daemon --ensure                  # 启动后台守护（已有则 no-op）
mycfg-display daemon --stop
mycfg-display lid close / lid open
mycfg-display doctor
```

GUI 使用：
- **Displays**：拖动显示器卡片 → 右侧参数面板修改 → `Apply layout…`；弹出倒计时确认窗口（20s），`Keep layout` 保存并保留，`Revert now`/关闭窗口/超时自动恢复。顶部快捷按钮可把 Laptop/External/Extend/Mirror 载入草稿再改。
- **Layouts**：内置布局卡片（缩略图 + Apply/Edit in draft）。
- **Profiles**：保存当前布局为新方案、Apply/Edit/Delete、Import/Export。
- **Settings**：热插拔开关、连接/断开目标方案、防抖毫秒、兜底轮询秒数、后台守护状态/启停、文件路径。
- **About**：版本、Hyprland 版本、数据/日志路径与快捷键提示。
- 当前配置与草稿区分：状态条显示 `Active · <方案>`、`Draft · unsaved changes` 或 `Live layout`；未确认的预览在确认前不会写入 `profiles.json`。

快捷键：`Mod+P` 仍循环方案（`hypr/binds.lua` → `monitors.cycle()` → `mycfg-display cycle`）；`Mod+Shift+P` 仍熄屏；合盖键保持不变；其余原有快捷键未改。可通过应用菜单打开 GUI（`mycfg-display.desktop`）。

`mycfg-desktop display-status/cycle/switch` 与 Noctalia Desktop 面板仍可用，显示数据来自同一 `mycfg-display` 引擎；`mycfg-desktop open display` 打开的现有面板包含 "Open display manager" 按钮启动完整 GUI。

## 配置文件

`~/.config/mycfg-display/profiles.json`（JSON，自动备份 `profiles.json.bak`）：

```json
{
  "version": 1,
  "active": "extend",
  "internal_prefixes": ["eDP-", "LVDS-", "DSI-"],
  "hotplug": {
    "enabled": true,
    "on_external_connected": "extend",
    "on_external_disconnected": "laptop",
    "debounce_ms": 800,
    "fallback_poll_seconds": 60
  },
  "profiles": {
    "extend": {
      "label": "Extend",
      "description": "External display on the left, built-in on the right",
      "kind": "extend",
      "builtin": true,
      "overrides": {}
    },
    "work": {
      "label": "Work",
      "description": "Saved from live layout",
      "kind": "fixed",
      "outputs": {
        "HDMI-A-1": {"enabled": true, "mode": "1920x1080@60", "scale": 1.0,
                     "transform": 0, "x": 2048, "y": 0, "vrr": false, "mirror": null},
        "eDP-1": {"enabled": true, "mode": "2560x1600@60", "scale": 1.25,
                  "transform": 0, "x": 0, "y": 0, "vrr": true, "mirror": null}
      }
    }
  }
}
```

- `kind` 支持 `internal-only`、`external-only`、`extend`、`mirror`、`fixed`；`fixed` 的 `outputs` 按端口保存完整参数，方案未包含的新连接显示器默认禁用，避免意外点屏。
- `overrides` 支持按角色 `internal`/`external` 或端口名覆盖 `mode`/`scale`/`transform`/`vrr`/`x`/`y`。
- 保存的模式必须在该显示器 `availableModes` 中；也可以写 `preferred` / `highres` / `highrr` / `maxwidth`。
- 持久化位置：**只写 `~/.config/mycfg-display/profiles.json`**（和 `.bak`）；不写 `hyprland.conf`、不生成 `hypr/monitors.lua` 片段，运行时与配置清楚分离。开机由 `hyprland.start` 启用守护恢复 active 方案。

## 调试与回滚

- 日志：`~/.local/state/mycfg-display/display.log`；状态文件：`hotplug-state.json`、`pending.json`、`lid-state.json`。
- 诊断：`mycfg-display doctor`；`hyprctl configerrors`；`hyprctl monitors all -j`。
- 手动回滚：
  - 运行时：`mycfg-display apply <之前的方案>`，或 `hyprctl reload` 回到 `monitors.lua` 兜底规则后由守护重套当前方案；
  - 方案文件：`cp ~/.config/mycfg-display/profiles.json.bak ~/.config/mycfg-display/profiles.json`；
  - 安装文件：先备份 `~/.config/hypr/monitors.lua`、`~/.config/hypr/hyprland.lua`、`~/.local/lib/mycfg-desktop`、`~/.local/share/noctalia/plugins/mycfg-desktop`；恢复旧文件即可；删除新安装的 `~/.local/bin/mycfg-display*`、`~/.local/lib/mycfg-display/`、`~/.local/share/mycfg-display/` 与 `~/.local/share/applications/mycfg-display.desktop`。
- 应用失败：后端自动按快照回滚并恢复至少一块输出；预览未确认：watcher 自动回滚并在下次启动时再次检查。
- 冲突保护：若同时运行其它显示器守护（如旧版 `monitors.lua` 的热插拔逻辑或外部 niri/kanshi），`doctor` 会检查 `~/.config/hypr/monitors.lua` 是否仍含旧 `TOPOLOGY_PROFILES`/`docked-*` 逻辑；本项目安装后 `monitors.lua` 已不再含旧逻辑。

## 测试

- `test/cases/99-mycfg-display.sh`：完整自动化测试（假 `hyprctl` 状态机 + 真实独立 watcher 子进程 + 真实 UNIX socket2 事件流）：
  - 模块语法编译；显示器发现/状态/doctor；
  - 布局引擎（逻辑尺寸/旋转、mode 校验、重叠/全关/缩放边界/镜像链拒绝、拖拽吸附、Extend/Mirror 排列）；
  - 方案解析（内置 kind、任意名称自定义 kind、单屏可用性、CRUD、导入导出、活动检测）；
  - fake Hyprland 上应用 laptop/external/extend/mirror、cycle、`hl.monitor` 写入与回读校验、非法布局拒绝；
  - 预览确认保存、取消、超时独立 watcher 自动回滚、过期 pending crash recovery；
  - 热插拔 `--once` 策略（接外接→extend、拔掉→laptop、手动方案保留、禁用开关）、合盖/开盖、socket2 事件防抖 + 守护处理 + 重插；
  - 事件解析；真实 Wayland 下 GUI 启动冒烟（无 Wayland 时 SKIP）。
- `test/cases/97-desktop.sh`：安装集成、`mycfg-desktop` 委托、Noctalia 插件 lint；沿用项目原有断言。真实 Noctalia 5.8 会话内用 `noctalia msg panel-open/toggle xendr1a/mycfg-desktop:displays`、`noctalia msg plugin xendr1a/mycfg-desktop:displays all apply-profile|preview-layout|confirm|cancel` 验证了弹层与预览回滚链路。
- **真实硬件手工测试（本机 Hyprland 0.57.2，eDP-1 2560x1600@60 scale1.25 VRR + HDMI-A-1 1920x1080@60）**：
  - 真实 `hyprctl monitors all -j` 读取；
  - 预览 `extend`（外接左、内置右）→ 倒计时结束自动回滚到原布局；
  - 预览 `external`（关闭 eDP-1）→ 自动回滚重新点亮 eDP-1；
  - 预览 `mirror`（eDP-1 镜像 HDMI-A-1）→ 自动回滚清除镜像并恢复坐标；
  - 预览修改 HDMI-A-1 刷新率 60→200 → 自动回滚恢复 60；
  - 以上均经真实 `hl.monitor` 执行与真实 watcher 进程回滚，未留下修改。
- **未验证**：物理拔插真实外接屏/合盖硬件事件（自动化测试覆盖了 `--once`、socket2 事件模拟；本机未实际拔线/合盖）；真实多外接屏（3 屏以上）排列；NVIDIA/多 GPU 场景；不同 Hyprland 版本兼容（仅 0.57.2）。

## 已知限制与设计取舍

- Hyprland 没有"主显示器"设置；工具用布局原点 `(0,0)` 作为 origin 概念，不伪造主屏切换。
- 镜像是 Hyprland 的 `mirror` 规则，镜像输出不出现在 `hyprctl monitors`（在 `monitors all` 中可见）；多显示器镜像源固定为外接优先/排序第一，其它需自定义。
- `hl.monitor()` 是 Hyprland 0.57 Lua 运行时接口；若未来 Hyprland 移除/变更该 Lua API，需要更新 `backend.monitor_lua()` 与对应测试（`doctor` 会报告版本/能力）。
- 预览倒计时 watcher 依赖独立进程；若用户同时杀死 watcher 与 GUI，下次打开 CLI/GUI/守护时会恢复过期 pending（过期为硬边界，不会把坏布局保留到下次启动）。
- 合盖策略以"有外接屏"为前提，与打包好的旧 My_config 行为一致；无外接屏时交给 logind 锁屏/挂起，不自动关屏。
- 开机 workspace 归一化已接回 `mycfg-display daemon` 启动流程：仅当启动时无客户端窗口，才把 workspace 1 移到启用的外接屏（无外接则内置屏）并聚焦；有窗口后绝不抢焦点。`test/cases/99` 用 fake hyprctl 覆盖了该逻辑，真实重启场景依赖实际登录会话验证。
- 热插拔守护与 `hyprland.start` 绑定；在非 Hyprland 会话启动会直接退出，不常驻。
- Noctalia 插件 `xendr1a/mycfg-desktop` 的顶栏 widget + 弹层面板是主入口，直接调用 `mycfg-display`（不复制引擎）；GTK GUI 为后备/调试界面。插件目录仍为 `noctalia/plugins/mycfg-desktop/`，入口 id 为 `xendr1a/mycfg-desktop:{displays-bar,displays,panel,launcher,open}`。
