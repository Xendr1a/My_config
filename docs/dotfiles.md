# 本机 dotfiles 说明

本仓库根目录就是配置树：`niri/`、`alacritty/`、`foot/`、`tmux/`、`noctalia/` 等目录对应 `~/.config/` 下的同名子目录，`home/` 对应家目录点文件，`local/bin/` 对应 `~/.local/bin/`。安装映射以根目录 `MANIFEST.tsv` 为准，`./install.sh` 按它安装，`./test/run --host` 校验实机漂移。

本文件说明的这批文件是 2026-11-29 从另一个仓库迁入的本机配置（原本放在 `ctf-toolkit` 的 `local/dotfiles` 分支）。仓库里所有本机私有信息已脱敏：路径写成 `/home/user`，位置信息留空，壁纸与头像文件名用占位名。

## 文件对照

| 仓库内路径 | 本机路径 | 说明 |
|---|---|---|
| `niri/config.kdl` | `~/.config/niri/config.kdl` | 本机改写：`include "outputs.kdl"`、不跑 `swaybg`、键位浮层用中文、Manggo 窗口规则；场景工作区不预先声明 |
| `niri/outputs.kdl` | `~/.config/niri/outputs.kdl` | Noctalia `niri-displays` 面板生成，别手改（MANIFEST 标 state） |
| `alacritty/alacritty.toml` | `~/.config/alacritty/alacritty.toml` | import Dragon Mist 主题、`[terminal.shell]` 起 tmux、0.92 不透明 + 14px 内边距 |
| `alacritty/themes/dragon-mist.toml` | `~/.config/alacritty/themes/dragon-mist.toml` | Dragon Mist 调色板唯一来源 |
| `foot/foot.ini` | `~/.config/foot/foot.ini` | include `themes/dragon-mist`、CaskaydiaCove 11pt、92% 不透明 + 模糊 |
| `foot/themes/dragon-mist` | `~/.config/foot/themes/dragon-mist` | 由 alacritty 主题派生的 16 色 |
| `tmux/.tmux.conf.local` | `~/.config/tmux/.tmux.conf.local` | 本地覆盖（前缀 Ctrl+x）；未写的键沿用 gpakosz 默认值 |
| `home/.zshrc` | `~/.zshrc` | p10k instant prompt、不 `exec tmux`、别名与本地 PATH |
| `home/.zshenv` | `~/.zshenv` | 所有 zsh 进程：`~/.local/bin` 置前、`JAVA_HOME` 指 JDK 17 |
| `p10k/.p10k.zsh` | `~/.p10k.zsh` | upstream p10k 配置 + Dragon Mist 配色（92 处段颜色） |
| `noctalia/settings.toml` | `~/.local/state/noctalia/settings.toml` | Noctalia 实际加载的生效版（MANIFEST 标 state） |
| `environment.d/java-env.conf` | `~/.config/environment.d/java-env.conf` | systemd 用户会话的 `JAVA_HOME` |
| `local/bin/scene` | `~/.local/bin/scene` | 场景切换：写作/演示/打题，用尾部空区，不依赖命名工作区 |

## Dragon Mist

色板以 `alacritty/themes/dragon-mist.toml` 为准（低饱和暖灰，背景 `#262421`，前景 `#c5c9c5`）：

| 角色 | hex |
|---|---|
| 绿（成功 / VCS clean） | `#9db69a` |
| 红（错误 / 冲突） | `#cd8781` |
| 黄（警告 / 修改） | `#cfbd95` |
| 蓝（信息 / 未跟踪） | `#9fb9c5` |
| 青（辅助） | `#a2b9b7` |
| 品红 | `#b8a8ba` |
| 灰（次级 / 弱化） | `#8d948d` / `#7a817b` / `#6f746e` |
| 文字 / 亮文字 | `#c5c9c5` / `#d7dbd5` |

foot 主题由它派生 16 色；p10k 按原 256 色的色相归到同族 hex、低饱和按明度归灰，`CRITICAL/ERROR/NOT_WRITABLE/NON_EXISTENT` 强制红，`WARNING/LOW/DISCONNECTED` 强制黄，`*_TEST_FOREGROUND` 强制绿。

## Noctalia：生效的是 state 那份

Noctalia 实际加载 `~/.local/state/noctalia/settings.toml`，它会覆盖 `~/.config/noctalia/settings.toml` 里的同名键。只改 `.config` 那份不生效——歌词栏与显示器栏就是在 state 那份的 `[bar.default] start` / `[plugins] enabled` 里挂上的。安装时两份都要铺；运行时会整份重写 state 那份，所以仓库里这份是"已知能工作"的快照，不是实时同步源。

## Java：17 固定

`JAVA_HOME` 固定指向 JDK 17，与 `~/.local/bin` 里的 `java`/`javac` 等 wrapper 同一套；系统自带 JDK 27 临时使用：`env JAVA_HOME=/usr/lib/jvm/default <命令>`。bash 不读 `~/.zshenv`，在 `~/.profile` 与 `~/.bashrc` 末尾各追加两行：

```bash
export PATH="$HOME/.local/bin:$PATH"
export JAVA_HOME="$HOME/opt/jdk/jdk-17.0.21+9"
```

已知限制：systemd 用户会话会忽略 `environment.d` 里的 `PATH`（实测 `systemctl --user show-environment` 不变），因此 systemd 直接拉起的进程里 `java` 可能仍是系统版本；Gradle/Maven 读 `JAVA_HOME`，不受影响。没有把 wrapper 链到 `/usr/local/bin`（需 root，且会改全系统默认）。

## scene：用尾部空区，不靠命名工作区

niri 26.04 的 `focus-workspace` / `move-window-to-workspace` 只接受已存在的区，不认识的名字直接 no-op，不会按需创建。所以 `scene` 不再依赖命名区：进入场景时聚焦尾部那个空工作区，niri 会在它进窗后自动补一个新的空区；离开并清空后旧区自动回收。

niri 26.04 也没有 `reload-config` action：保存配置文件即热重载，手动等价命令是 `niri msg action load-config-file`。

## 不做

- 不直接推 `main`：改动走分支 + PR。
- 不改 `tmux/.tmux.conf`（oh-my-tmux 上游主文件）。
- 不把本机私有信息（真实家目录、位置、壁纸/头像文件名）写回仓库。
