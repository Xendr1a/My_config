#!/usr/bin/python3
"""mycfg-display CLI for Hyprland: status, profiles, apply/preview/confirm, daemon, lid, doctor."""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import backend
import config
import hotplug
import layout
import profiles
import rollback
from config import Problem
from log import make_logger


def _json(data):
    print(json.dumps({"ok": True, **data}, ensure_ascii=False))


def _load_json_file(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise Problem(f"无法读取布局文件 {path}：{error}") from error


def active_workspace():
    try:
        result = backend.hyprctl("activeworkspace", "-j", timeout=2)
        raw = json.loads(result.stdout)
    except (Problem, ValueError):
        return None
    if not isinstance(raw, dict):
        return None
    tiled = raw.get("tiledLayout")
    return {
        "id": raw.get("id"),
        "name": raw.get("name"),
        "monitor": raw.get("monitor"),
        "layout": tiled if isinstance(tiled, str) and tiled else None,
    }


def cmd_status(args):
    rollback.recover_pending(log=make_logger(quiet=True))
    store, monitors = profiles.load(create=True)
    listing = profiles.list_profiles(store, monitors)
    active = listing["active"]
    active_label = store["profiles"].get(active, {}).get("label") if active else None
    usable = [{"name": item["name"], "label": item["label"]} for item in listing["profiles"] if item["available"]]
    ws = active_workspace()
    return {
        "hyprland": _safe(backend.hypr_version),
        "outputs": monitors,
        "active": active,
        "active_label": active_label,
        "usable": usable,
        "profiles": listing["profiles"],
        "layout": ws["layout"] if ws else None,
        "workspace": ws,
        "live_layout": layout.layout_from_monitors(monitors),
        "daemon": hotplug.daemon_status(),
        "pending": rollback.pending_status(),
        "paths": config.paths_summary(),
        "config": str(config.config_file()),
    }


def cmd_profiles(args):
    store, monitors = profiles.load(create=True)
    return profiles.list_profiles(store, monitors)


def cmd_apply(args):
    log = make_logger(quiet=True)
    store, monitors = profiles.load(create=True)
    if args.profile not in store["profiles"]:
        raise Problem(f"未知布局方案：{args.profile}")
    if args.preview:
        resolved = profiles.resolve_profile(args.profile, store, monitors)
        result = rollback.begin_preview(resolved["layout"], profile_name=args.profile,
                                        timeout=args.timeout, monitors=monitors,
                                        commit={"action": "set_active", "profile": args.profile}, log=log)
        return {**result, "profile": args.profile, "label": resolved["label"], "preview": True}
    result = profiles.apply_profile(args.profile, store, monitors, persist=not args.no_persist, log=log)
    return result


def cmd_cycle(args):
    log = make_logger(quiet=True)
    store, monitors = profiles.load(create=True)
    if args.preview:
        target, previous, available = profiles.cycle_target(store, monitors)
        resolved = profiles.resolve_profile(target, store, monitors)
        result = rollback.begin_preview(resolved["layout"], profile_name=target, timeout=args.timeout,
                                        monitors=monitors,
                                        commit={"action": "set_active", "profile": target}, log=log)
        return {**result, "profile": target, "previous": previous, "preview": True,
                "label": resolved["label"]}
    result = profiles.cycle_profile(store, monitors, persist=not args.no_persist, log=log)
    return result


def _commit_from_args(args):
    if args.save_current:
        if not args.commit_profile:
            raise Problem("--save-current 需要 --commit-profile NAME")
        return {"action": "save_current", "profile": args.commit_profile,
                "label": args.label, "description": args.description, "set_active": True}
    if args.update_profile:
        if not args.commit_profile:
            raise Problem("--update-profile 需要 --commit-profile NAME")
        return {"action": "update_outputs", "profile": args.commit_profile, "set_active": True}
    if args.commit_profile:
        return {"action": "set_active", "profile": args.commit_profile}
    return {}


def cmd_apply_layout(args):
    log = make_logger(quiet=True)
    store, monitors = profiles.load(create=True)
    if args.json is not None:
        try:
            layout_spec = json.loads(args.json)
        except ValueError as error:
            raise Problem(f"--json 不是有效 JSON：{error}") from error
    else:
        layout_spec = _load_json_file(args.file)
    commit = _commit_from_args(args)
    if args.preview:
        result = rollback.begin_preview(layout_spec, profile_name=args.commit_profile,
                                        timeout=args.timeout, monitors=monitors, commit=commit, log=log)
        return {**result, "preview": True}
    result = backend.apply_layout(layout_spec, monitors, log=log)
    if commit:
        rollback._commit_store(commit, log=log)
    if args.commit_profile and args.commit_profile in store["profiles"]:
        profiles.touch_apply_state(store, result["monitors"], args.commit_profile)
    return result


def cmd_confirm(args):
    log = make_logger(quiet=True)
    pending = rollback.confirm(args.token, log=log)
    return {"confirmed": True, "token": args.token, "profile": pending.get("profile_name"),
            "deadline": pending.get("deadline")}


def cmd_cancel(args):
    log = make_logger(quiet=True)
    return rollback.cancel(args.token, log=log)


def cmd_pending(args):
    return {"pending": rollback.pending_status()}


def cmd_recover(args):
    return rollback.recover_pending(log=make_logger(quiet=True), spawn=not args.no_spawn)


def cmd_save(args):
    store, monitors = profiles.load(create=True)
    result = profiles.save_current(store, args.name, monitors, label=args.label,
                                   description=args.description, set_active=not args.no_activate)
    return result


def cmd_delete(args):
    store, _ = profiles.load(create=True)
    return profiles.delete_profile(store, args.name)


def cmd_update(args):
    store, _ = profiles.load(create=True)
    outputs = _load_json_file(args.layout) if args.layout else None
    return profiles.update_profile(store, args.name, label=args.label, description=args.description,
                                   outputs=outputs, set_active=args.activate)


def cmd_clone(args):
    store, _ = profiles.load(create=True)
    return profiles.clone_profile(store, args.source, args.name, label=args.label)


def cmd_export(args):
    store, _ = profiles.load(create=True)
    path = args.file or str(config.config_file())
    config.export_store(store, path)
    return {"exported": path, "profiles": list(store.get("profiles", {}))}


def cmd_import(args):
    incoming = config.import_store(args.file, merge=args.merge)
    saved = config.save_store(incoming, backup=True)
    return {"imported": args.file, "merge": bool(args.merge), "profiles": list(saved.get("profiles", {}))}


def cmd_daemon(args):
    if args.stop:
        return hotplug.stop_daemon(log=make_logger(quiet=True))
    log = make_logger(quiet=args.once or args.ensure or args.dry_run)
    return hotplug.run_daemon(once=args.once, ensure=args.ensure, dry_run=args.dry_run,
                              force=args.force, log=log)


def cmd_lid(args):
    store, monitors = profiles.load(create=True)
    return hotplug.lid_action(args.action, store, log=make_logger(quiet=True))


def cmd_doctor(args):
    checks = []

    def add(name, ok, detail=""):
        checks.append({"check": name, "ok": bool(ok), "detail": str(detail)})

    hypr_bin = shutil.which(backend.hyprctl_bin()) or os.environ.get("MYCFG_HYPRCTL_BIN")
    add("hyprctl", bool(hypr_bin), hypr_bin or "找不到 hyprctl")
    version = None
    monitors = None
    if hypr_bin:
        try:
            version = backend.hypr_version()
            add("hyprland-version", True, version)
            monitors = backend.read_monitors()
            add("monitors", len(monitors) > 0, f"{len(monitors)} 块：" + ", ".join(
                f"{m['name']}{' (off)' if m['disabled'] else ''}" for m in monitors))
        except Problem as error:
            add("hyprland-ipc", False, error)
    socket2 = backend.find_socket2()
    add("socket2", bool(socket2), socket2 or "找不到 Hyprland socket2")
    try:
        raw = config.read_json(config.config_file(), default=None)
        if raw is None:
            add("profiles-file", False, f"尚未生成 {config.config_file()}（运行 status 会自动初始化）")
        else:
            store = config.validate_store(raw, config.config_file())
            add("profiles-file", True, str(config.config_file()))
            if monitors is not None:
                available = []
                for name in profiles.profiles_order(store):
                    ok, reason = profiles.profile_available(name, store, monitors)
                    add(f"profile-{name}", ok, reason or "可用")
                    if ok:
                        available.append(name)
                add("profiles-usable", bool(available), f"可用方案：{', '.join(available) or '无'}")
                active = profiles.detect_active(store, monitors)
                add("active-profile", True, active or "当前布局未匹配任何已保存方案")
                overlaps = layout.find_overlaps(layout.layout_from_monitors(monitors), monitors)
                add("live-layout", not overlaps,
                    "当前布局无重叠" if not overlaps else "当前运行布局有重叠：" + ", ".join(f"{a}↔{b}" for a, b in overlaps))
    except Problem as error:
        add("profiles-file", False, error)
    config_file = config.config_home() / "hypr/monitors.lua"
    try:
        text = config_file.read_text(encoding="utf-8")
        duplicate = "TOPOLOGY_PROFILES" in text or "docked-dp" in text or "docked-hdmi" in text
        add("hypr-monitors-lua", not duplicate,
            str(config_file) if not duplicate else f"{config_file} 仍含旧版热插拔/档位逻辑，会和守护冲突；请运行 install.sh --apply 更新")
    except OSError as error:
        add("hypr-monitors-lua", False, f"无法读取 {config_file}：{error}")
    try:
        result = backend.hyprctl("configerrors", timeout=2)
        errors = result.stdout.strip()
        add("hyprland-configerrors", not errors, errors or "无配置错误")
    except Problem:
        pass
    daemon = hotplug.daemon_status()
    add("daemon-running", daemon["running"], f"pid={daemon['pid']}" if daemon["running"] else "未运行（hyprland.start 会自动拉起）")
    pending = rollback.pending_status()
    add("pending-preview", True, pending or "无待确认预览")
    add("log", True, str(config.log_path()))
    add("python", True, sys.version.split()[0])
    essential = {"hyprctl", "hyprland-version", "monitors", "socket2", "profiles-file", "hypr-monitors-lua"}
    return {"checks": checks, "ok": all(c["ok"] for c in checks if c["check"] in essential),
            "version": version, "paths": config.paths_summary()}


def _safe(fn, *args):
    try:
        return fn(*args)
    except Problem:
        return None


def cmd_rollback_watch(args):
    log = make_logger(quiet=True)
    return {"exit": rollback.rollback_watch(args.token, log=log)}


def build_parser():
    parser = argparse.ArgumentParser(prog="mycfg-display", description="Hyprland multi-display manager (profiles, layout, hotplug, rollback)")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status", help="live monitors, active profile, daemon and pending state")
    sub.add_parser("profiles", help="list profiles with availability")
    cmd = sub.add_parser("apply", help="apply a profile")
    cmd.add_argument("profile")
    cmd.add_argument("--no-persist", action="store_true", help="apply runtime only, do not change active profile")
    cmd.add_argument("--preview", action="store_true", help="apply with countdown + auto rollback")
    cmd.add_argument("--timeout", type=int, default=rollback.DEFAULT_TIMEOUT)
    cmd = sub.add_parser("cycle", help="cycle to next available profile")
    cmd.add_argument("--no-persist", action="store_true")
    cmd.add_argument("--preview", action="store_true")
    cmd.add_argument("--timeout", type=int, default=rollback.DEFAULT_TIMEOUT)
    cmd = sub.add_parser("apply-layout", help="apply a layout JSON file or inline JSON for all connected outputs")
    cmd.add_argument("file", nargs="?")
    cmd.add_argument("--json", help="layout JSON string (instead of a file)")
    cmd.add_argument("--preview", action="store_true")
    cmd.add_argument("--timeout", type=int, default=rollback.DEFAULT_TIMEOUT)
    cmd.add_argument("--commit-profile", help="profile name saved/activated on confirm")
    cmd.add_argument("--save-current", action="store_true", help="save applied live layout as fixed profile on confirm")
    cmd.add_argument("--update-profile", action="store_true", help="update existing fixed profile outputs on confirm")
    cmd.add_argument("--label")
    cmd.add_argument("--description")
    cmd = sub.add_parser("confirm", help="confirm a preview token and persist")
    cmd.add_argument("token")
    cmd = sub.add_parser("cancel", help="revert a preview now")
    cmd.add_argument("token")
    sub.add_parser("pending", help="show pending preview")
    cmd = sub.add_parser("recover", help="recover an expired preview or re-arm dead watcher")
    cmd.add_argument("--no-spawn", action="store_true")
    cmd = sub.add_parser("save", help="save current live layout as a fixed profile")
    cmd.add_argument("name")
    cmd.add_argument("--label")
    cmd.add_argument("--description")
    cmd.add_argument("--no-activate", action="store_true")
    cmd = sub.add_parser("delete", help="delete a profile")
    cmd.add_argument("name")
    cmd = sub.add_parser("update", help="update profile metadata / outputs")
    cmd.add_argument("name")
    cmd.add_argument("--label")
    cmd.add_argument("--description")
    cmd.add_argument("--layout", help="layout JSON file")
    cmd.add_argument("--activate", action="store_true")
    cmd = sub.add_parser("clone", help="clone a profile")
    cmd.add_argument("source")
    cmd.add_argument("name")
    cmd.add_argument("--label")
    cmd = sub.add_parser("export", help="export profiles JSON")
    cmd.add_argument("file", nargs="?")
    cmd = sub.add_parser("import", help="import profiles JSON")
    cmd.add_argument("file")
    cmd.add_argument("--merge", action="store_true")
    cmd = sub.add_parser("daemon", help="hotplug daemon (socket2 events)")
    cmd.add_argument("--once", action="store_true")
    cmd.add_argument("--ensure", action="store_true", help="start a detached daemon if none is running")
    cmd.add_argument("--dry-run", action="store_true")
    cmd.add_argument("--force", action="store_true")
    cmd.add_argument("--stop", action="store_true")
    cmd = sub.add_parser("lid", help="lid switch policy")
    cmd.add_argument("action", choices=("close", "open"))
    sub.add_parser("doctor", help="diagnostic checks")
    cmd = sub.add_parser("rollback-watch", help=argparse.SUPPRESS)
    cmd.add_argument("--token", required=True)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    handlers = {
        "status": cmd_status,
        "profiles": cmd_profiles,
        "apply": cmd_apply,
        "cycle": cmd_cycle,
        "apply-layout": cmd_apply_layout,
        "confirm": cmd_confirm,
        "cancel": cmd_cancel,
        "pending": cmd_pending,
        "recover": cmd_recover,
        "save": cmd_save,
        "delete": cmd_delete,
        "update": cmd_update,
        "clone": cmd_clone,
        "export": cmd_export,
        "import": cmd_import,
        "daemon": cmd_daemon,
        "lid": cmd_lid,
        "doctor": cmd_doctor,
        "rollback-watch": cmd_rollback_watch,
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
