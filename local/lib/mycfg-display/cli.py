#!/usr/bin/env python3
"""mycfg-display: Niri multi-display manager for My_config (CLI, JSON output)."""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import backend
import hotplug
import layout
import profiles
from backend import Problem

DEFAULT_KEYS_INCLUDE = 'include "display-keys.kdl" optional=true'


def _json(data):
    print(json.dumps({"ok": True, **data}, ensure_ascii=False))


def _config_path_for_install():
    override = os.environ.get("MYCFG_NIRI_CONFIG")
    if override:
        return Path(override)
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return Path(base) / "niri" / "config.kdl"


def cmd_status(args):
    config = profiles.load()
    outputs = backend.snapshot()
    saved = layout.load_blocks()
    active = profiles.detect_active(outputs, config, saved)
    internal, external = profiles.split_roles(outputs, config)
    state = hotplug.read_state()
    return {
        "socket": backend.find_socket(),
        "version": _safe(backend.version),
        "outputs": outputs,
        "internal": internal,
        "external": external,
        "active_profile": active,
        "active_label": (config["profiles"].get(active) or {}).get("label") if active else None,
        "saved_layout": {"path": str(layout.outputs_path()), "exists": layout.outputs_path().exists(),
                         "blocks": sorted(saved)},
        "hotplug_state": state,
        "log": str(hotplug.log_path()),
    }


def cmd_profiles(args):
    config = profiles.load()
    outputs = backend.snapshot()
    saved = layout.load_blocks()
    active = profiles.detect_active(outputs, config, saved)
    items = []
    for name, spec in config["profiles"].items():
        available, reason = profiles.profile_available(name, outputs, config)
        items.append({
            "name": name,
            "label": spec.get("label", name),
            "layout": spec.get("layout"),
            "available": available,
            "reason": reason,
            "active": name == active,
        })
    return {"profiles": items, "active": active}


def cmd_apply(args):
    config = profiles.load()
    saved = layout.load_blocks() if (config["profiles"].get(args.profile, {}).get("layout") == "custom") else None
    result = profiles.apply_profile(args.profile, config, persist=not args.no_save, dry_run=args.dry_run,
                                    saved_blocks=saved, layout=layout)
    return result


def cmd_cycle(args):
    config = profiles.load()
    outputs = backend.snapshot()
    saved = layout.load_blocks()
    active = profiles.detect_active(outputs, config, saved)
    available = [name for name in profiles.CYCLE_ORDER if profiles.profile_available(name, outputs, config)[0]]
    if not available:
        raise Problem("当前连接的输出没有可切换的布局")
    if len(available) == 1:
        target = available[0]
        if active == target and not args.force:
            return {"changed": False, "active": active, "message": f"只有 {config['profiles'][target].get('label', target)} 可用"}
    else:
        if active in available:
            target = available[(available.index(active) + 1) % len(available)]
        else:
            target = available[0]
    result = profiles.apply_profile(target, config, persist=not args.no_save, dry_run=args.dry_run,
                                    saved_blocks=saved if target == "custom" else None, layout=layout)
    return {"changed": True, **result}


def _verify_change(port, check, timeout=2.0):
    deadline = time.monotonic() + timeout
    while True:
        item = backend.by_port(backend.snapshot()).get(port)
        if item is not None and check(item):
            return item
        if time.monotonic() >= deadline:
            raise Problem(f"{port} 的修改未生效（niri 未报错但状态未改变）")
        time.sleep(0.1)


def cmd_set(args):
    config = profiles.load()
    outputs = backend.snapshot()
    live = backend.by_port(outputs)
    port = args.port
    if port not in live:
        raise Problem(f"未找到输出 {port}；当前输出：{', '.join(live) or '无'}")
    item = live[port]
    action = args.action
    actions = []
    if action == "on":
        if not item["enabled"]:
            backend.enable(port)
            backend.wait_for(port, True)
            actions.append(f"启用 {port}")
    elif action == "off":
        enabled = backend.enabled_ports(outputs)
        if item["enabled"] and len(enabled) <= 1:
            raise Problem(f"{port} 是最后一块点亮的屏幕，拒绝关闭（避免黑屏）")
        if item["enabled"]:
            backend.disable(port)
            _verify_change(port, lambda x: not x["enabled"])
            after = backend.by_port(backend.snapshot())
            if not any(x["enabled"] for x in after.values()):
                backend.enable(port)
                backend.wait_for(port, True)
                raise Problem("关闭后没有任何点亮的输出，已恢复该输出")
            actions.append(f"关闭 {port}")
    elif action == "mode":
        wanted = backend.match_mode(item, " ".join(args.values))
        if wanted is None:
            backend.set_mode(port, "auto")
            actions.append(f"设置 {port} 模式 auto")
        else:
            backend.set_mode(port, wanted)
            want_w, want_h, want_r = profiles._mode_triplet(wanted)
            _verify_change(port, lambda x: x["enabled"] and (x["width"], x["height"]) == (want_w, want_h)
                           and abs(x["refresh"] - want_r) <= 0.5)
            actions.append(f"设置 {port} 模式 {wanted}")
    elif action == "scale":
        if len(args.values) != 1:
            raise Problem("scale 需要且只需要一个数值")
        scale = backend.validate_scale(args.values[0])
        backend.set_scale(port, scale)
        _verify_change(port, lambda x: abs(x["scale"] - scale) <= 0.001)
        actions.append(f"设置 {port} 缩放 {scale}")
    elif action == "transform":
        if len(args.values) != 1:
            raise Problem("transform 需要且只需要一个值")
        transform = backend.validate_transform(args.values[0])
        backend.set_transform(port, transform)
        _verify_change(port, lambda x: x["transform"] == transform)
        actions.append(f"设置 {port} 旋转 {transform}")
    elif action == "position":
        if len(args.values) != 2:
            raise Problem("position 需要 X Y 两个整数")
        x, y = backend.validate_position(args.values[0], args.values[1])
        backend.set_position(port, x, y)
        _verify_change(port, lambda z: (z["x"], z["y"]) == (x, y))
        actions.append(f"设置 {port} 位置 ({x}, {y})")
    elif action == "vrr":
        if len(args.values) != 1 or args.values[0] not in ("on", "off"):
            raise Problem("vrr 参数为 on 或 off")
        want = args.values[0] == "on"
        if want and not item["vrr_supported"]:
            raise Problem(f"{port} 不支持 VRR")
        backend.set_vrr(port, want)
        _verify_change(port, lambda x: x["vrr_enabled"] == want)
        actions.append(f"设置 {port} VRR {'on' if want else 'off'}")
    else:
        raise Problem(f"未知操作：{action}")
    final = backend.snapshot()
    saved = None
    if not args.no_save:
        focus = next((x["port"] for x in final if x["focused"]), None)
        saved = layout.save_outputs(final, focus_port=focus, config=config, force=args.force)
    return {"port": port, "actions": actions, "outputs": final, "saved": saved}


def cmd_save(args):
    config = profiles.load()
    outputs = backend.snapshot()
    focus = next((x["port"] for x in outputs if x["focused"]), None)
    saved = layout.save_outputs(outputs, focus_port=focus, config=config, force=args.force)
    return {"saved": saved, "outputs": outputs}


def cmd_restore(args):
    config = profiles.load()
    path = layout.outputs_path()
    if args.backup:
        path = Path(str(path) + ".bak")
    if not path.exists():
        raise Problem(f"找不到可恢复的布局文件：{path}")
    blocks = layout.parse_blocks(path.read_text(encoding="utf-8"))
    if not blocks:
        raise Problem(f"{path} 中没有输出布局块")
    result = profiles.apply_profile("custom", config, persist=not args.no_save, saved_blocks=blocks, layout=layout)
    return {"restored_from": str(path), **result}


def cmd_daemon(args):
    config = profiles.load()
    log = hotplug.make_logger(quiet=args.once)
    result = hotplug.run_daemon(config, once=args.once, dry_run=args.dry_run, force=args.force,
                                log=log, ignore_plugin=args.ignore_plugin)
    return result


def cmd_doctor(args):
    config = profiles.load()
    checks = []
    socket = backend.find_socket()

    def add(name, ok, detail=""):
        checks.append({"check": name, "ok": bool(ok), "detail": str(detail)})

    add("niri-ipc-socket", socket is not None, socket or "未找到 NIRI_SOCKET 或 niri.*.sock")
    version = None
    outputs = None
    if socket:
        try:
            version = backend.version()
            add("niri-version", True, version)
            outputs = backend.snapshot()
            add("niri-outputs", len(outputs) > 0, f"{len(outputs)} 个输出：" + ", ".join(
                f"{x['port']}{'' if x['enabled'] else '(off)'}" for x in outputs))
        except Problem as error:
            add("niri-ipc", False, error)
    else:
        add("niri-ipc", False, "当前不是 Niri 会话，IPC 不可用")

    config_path = _config_path_for_install()
    config_text = None
    try:
        config_text = config_path.read_text(encoding="utf-8")
    except OSError as error:
        add("niri-config", False, f"读不到 {config_path}：{error}")
    if config_text is not None:
        add("niri-config", True, str(config_path))
        has_outputs = bool(re.search(r'include\s+"[^"]*outputs\.kdl"', config_text))
        add("include-outputs", has_outputs,
            "已包含 outputs.kdl" if has_outputs else 'config.kdl 需要 include "outputs.kdl"（或 optional=true）')
        has_keys = bool(re.search(r'include\s+"[^"]*display-keys\.kdl"', config_text))
        add("include-display-keys", has_keys,
            "已包含 display-keys.kdl" if has_keys else "缺少 display-keys.kdl；运行 mycfg-display install-config")
        try:
            result = subprocess.run([backend.niri_binary(), "validate", "--config", str(config_path)],
                                    capture_output=True, text=True, timeout=10, env=backend._env())
            add("niri-validate-config", result.returncode == 0,
                "配置校验通过" if result.returncode == 0 else (result.stderr.strip().splitlines() or ["校验失败"])[0])
        except OSError as error:
            add("niri-validate-config", False, f"无法执行 niri validate：{error}")

    out_path = layout.outputs_path()
    if out_path.exists():
        text = out_path.read_text(encoding="utf-8")
        add("outputs-managed", any(m in text for m in layout.MANAGED_MARKERS),
            str(out_path))
        blocks = layout.parse_blocks(text)
        add("outputs-blocks", len(blocks) > 0, f"{len(blocks)} 块：{', '.join(sorted(blocks))}")
        code, message = layout.default_validate(out_path)
        add("outputs-validate", code == 0, message or "outputs.kdl 校验通过")
        add("outputs-never-off", not re.search(r'^\s*off\s*$', text, re.M),
            "outputs.kdl 不保存 off 状态")
    else:
        add("outputs-file", False, f"尚未生成 {out_path}（apply/set/save 后写入）")

    profiles_file = profiles.config_file()
    add("profiles-json", profiles_file.exists(), str(profiles_file))
    if outputs is not None:
        for name in profiles.CYCLE_ORDER:
            available, reason = profiles.profile_available(name, outputs, config)
            add(f"profile-{name}", available, reason or "可用")
        mirror_spec = config["profiles"].get("mirror") or {}
        add("profile-mirror", bool(mirror_spec.get("unsupported")), mirror_spec.get("unsupported") or "未标注不可用原因")
    add("udevadm", shutil.which("udevadm") is not None, "热插拔监听依赖 udevadm monitor")
    plugin = hotplug.plugin_installed_and_enabled()
    add("noctalia-plugin-conflict", not plugin,
        "检测到已启用的 xendr1a/niri-displays（GUI 面板）；守护会礼让退出，二者只留一个控制器" if plugin
        else "未检测到冲突的 niri-displays 插件")
    state = hotplug.read_state()
    add("hotplug-state", state is not None, state or "尚无热插拔状态记录")
    add("log-path", True, str(hotplug.log_path()))
    return {"checks": checks, "ok": all(item["ok"] for item in checks if item["check"] not in
                                        ("outputs-file", "hotplug-state", "noctalia-plugin-conflict",
                                         "include-display-keys"))}


def cmd_install_config(args):
    path = _config_path_for_install()
    if not path.exists():
        raise Problem(f"找不到 Niri 配置：{path}")
    text = path.read_text(encoding="utf-8")
    if re.search(r'include\s+"[^"]*display-keys\.kdl"', text):
        return {"changed": False, "path": str(path), "message": "已包含 display-keys.kdl"}
    addition = f"\n// 显示器布局快捷键（mycfg-display）\n{DEFAULT_KEYS_INCLUDE}\n"
    new_text = text.rstrip("\n") + "\n" + addition
    mode = path.stat().st_mode & 0o777
    timestamp = time.strftime("%Y%m%d%H%M%S")
    backup = Path(f"{path}.bak-display-{timestamp}")
    suffix = 1
    while backup.exists():
        backup = Path(f"{path}.bak-display-{timestamp}.{suffix}")
        suffix += 1
    backup.write_text(text, encoding="utf-8")
    os.chmod(backup, 0o600)
    fd, candidate_name = tempfile.mkstemp(prefix=f".{path.name}.cand-", suffix=".kdl", dir=path.parent)
    candidate = Path(candidate_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(new_text)
        result = subprocess.run([backend.niri_binary(), "validate", "--config", str(candidate)],
                                capture_output=True, text=True, timeout=10, env=backend._env())
        if result.returncode != 0:
            raise Problem("写入 include 后的配置未通过 niri validate，未改原文件：" +
                          (result.stderr.strip().splitlines() or ["校验失败"])[0])
        os.chmod(candidate, mode)
        os.replace(candidate, path)
    except Exception:
        try:
            candidate.unlink()
        except OSError:
            pass
        raise
    return {"changed": True, "path": str(path), "backup": str(backup), "include": DEFAULT_KEYS_INCLUDE}


def _safe(fn, *args):
    try:
        return fn(*args)
    except Problem:
        return None


def build_parser():
    parser = argparse.ArgumentParser(prog="mycfg-display", description="Niri 多显示器管理（布局档位、输出控制、热插拔、持久化）")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("status", help="查看当前显示器状态、活动布局和已保存布局")

    sub.add_parser("profiles", help="列出布局档位及可用性")

    cmd = sub.add_parser("apply", help="应用布局档位")
    cmd.add_argument("profile", help="布局名（laptop / external / extend / mirror / custom ...）")
    cmd.add_argument("--no-save", action="store_true", help="只在本次会话生效，不写 outputs.kdl")
    cmd.add_argument("--dry-run", action="store_true", help="只打印要执行的动作")

    cmd = sub.add_parser("cycle", help="在内屏/外接/扩展布局间循环切换")
    cmd.add_argument("--no-save", action="store_true")
    cmd.add_argument("--dry-run", action="store_true")
    cmd.add_argument("--force", action="store_true", help="只有一种可用布局时也强制重放")

    cmd = sub.add_parser("set", help="调整单块输出（on/off/mode/scale/transform/position/vrr）")
    cmd.add_argument("port")
    cmd.add_argument("action", help="on | off | mode | scale | transform | position | vrr")
    cmd.add_argument("values", nargs="*")
    cmd.add_argument("--no-save", action="store_true")
    cmd.add_argument("--force", action="store_true", help="允许覆盖非本工具生成的 outputs.kdl")

    cmd = sub.add_parser("save", help="把当前实时布局保存到 outputs.kdl")
    cmd.add_argument("--force", action="store_true")

    cmd = sub.add_parser("restore", help="把已保存的 outputs.kdl（或 .bak）恢复到当前会话")
    cmd.add_argument("--backup", action="store_true", help="从 outputs.kdl.bak 恢复")
    cmd.add_argument("--no-save", action="store_true")

    cmd = sub.add_parser("daemon", help="外接屏插拔自动切换守护进程")
    cmd.add_argument("--once", action="store_true", help="只按热插拔策略检查一次")
    cmd.add_argument("--dry-run", action="store_true")
    cmd.add_argument("--force", action="store_true", help="忽略已记录的外接屏集合，强制重放策略")
    cmd.add_argument("--ignore-plugin", action="store_true", help="即使 Noctalia niri-displays 插件已启用也运行")

    sub.add_parser("doctor", help="诊断检查（IPC、配置校验、include、服务、冲突）")

    sub.add_parser("install-config", help="在 ~/.config/niri/config.kdl 加入 display-keys.kdl include（带备份与校验）")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    handlers = {
        "status": cmd_status,
        "profiles": cmd_profiles,
        "apply": cmd_apply,
        "cycle": cmd_cycle,
        "set": cmd_set,
        "save": cmd_save,
        "restore": cmd_restore,
        "daemon": cmd_daemon,
        "doctor": cmd_doctor,
        "install-config": cmd_install_config,
    }
    try:
        result = handlers[args.command](args)
    except (Problem, OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        print(json.dumps({"ok": False, "error": str(error)}, ensure_ascii=False))
        return 1
    _json(result)
    if args.command == "doctor" and not result.get("ok", True):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
