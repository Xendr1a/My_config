"""Profile definitions, role resolution and safe layout application.

Profiles (Laptop/External/Extend/Mirror/Custom) are data in
~/.config/mycfg-display/profiles.json. Niri has no output mirroring in 26.12,
so `mirror` is listed with an explicit unsupported reason instead of being faked.
"""
import copy
import json
import os
import sys
from pathlib import Path

import backend
from backend import Problem

DEFAULT_PROFILES = {
    "version": 1,
    "internal_ports": list(backend.INTERNAL_PREFIXES),
    "profiles": {
        "laptop": {"label": "仅内屏", "layout": "internal-only", "focus": "internal"},
        "external": {"label": "仅外接屏", "layout": "external-only", "focus": "external"},
        "extend": {"label": "扩展桌面", "layout": "extend", "focus": "external"},
        "mirror": {
            "label": "镜像",
            "layout": "mirror",
            "unsupported": "niri 26.12 不支持输出镜像（配置节点 mirror 会报 unexpected node，合成器提示 Mirroring is not yet supported）",
        },
        "custom": {"label": "自定义布局", "layout": "custom", "focus": "saved"},
    },
    "overrides": {},
    "hotplug": {
        "on_external_connected": "external",
        "on_external_disconnected": "laptop",
        "debounce_ms": 800,
        "fallback_poll_seconds": 60,
        "yield_to_noctalia_plugin": True,
    },
}

CYCLE_ORDER = ("laptop", "external", "extend")


def defaults():
    return copy.deepcopy(DEFAULT_PROFILES)


def load(path=None):
    path = Path(path) if path else config_file()
    if not path.exists():
        return defaults()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise Problem(f"无法读取配置文件 {path}：{error}") from error
    if not isinstance(raw, dict):
        raise Problem(f"{path} 必须是 JSON 对象")
    merged = defaults()
    for key in ("internal_ports", "overrides", "hotplug"):
        if isinstance(raw.get(key), (dict, list)):
            merged[key] = raw[key]
    if isinstance(raw.get("profiles"), dict):
        for name, spec in raw["profiles"].items():
            if isinstance(spec, dict):
                base = merged["profiles"].get(name, {})
                merged["profiles"][name] = {**base, **spec}
    return merged


def is_internal(port, config):
    prefixes = tuple(config.get("internal_ports") or backend.INTERNAL_PREFIXES)
    return port.startswith(prefixes)


def split_roles(outputs, config):
    internal = [item["port"] for item in outputs if is_internal(item["port"], config)]
    external = [item["port"] for item in outputs if not is_internal(item["port"], config)]
    return internal, external


def profile_available(name, outputs, config):
    """Return (available, reason) for a profile given connected outputs."""
    spec = config.get("profiles", {}).get(name)
    if not isinstance(spec, dict):
        return False, f"未定义布局：{name}"
    if spec.get("unsupported"):
        return False, str(spec["unsupported"])
    internal, external = split_roles(outputs, config)
    layout = spec.get("layout")
    if layout == "internal-only":
        if not internal:
            return False, "未检测到内置屏"
        return True, ""
    if layout == "external-only":
        if not external:
            return False, "未检测到外接屏"
        return True, ""
    if layout == "extend":
        if not external:
            return False, "扩展桌面需要外接屏"
        return True, ""
    if layout == "mirror":
        return False, "niri 26.12 不支持输出镜像"
    if layout == "custom":
        return True, ""
    return False, f"未知布局类型：{layout}"


def resolve(name, outputs, config, saved_blocks=None):
    """Turn a profile into a concrete plan for the currently connected outputs."""
    spec = config.get("profiles", {}).get(name)
    if not isinstance(spec, dict):
        raise Problem(f"未知布局：{name}")
    if spec.get("unsupported"):
        raise Problem(f"布局 {name}（{spec.get('label', name)}）不可用：{spec['unsupported']}")
    internal, external = split_roles(outputs, config)
    layout = spec.get("layout")
    enabled_now = backend.enabled_ports(outputs)
    by_port = backend.by_port(outputs)

    overrides = {}
    raw_overrides = config.get("overrides") or {}
    for port in internal + external:
        role = "internal" if port in internal else "external"
        for key in (role, port):
            value = raw_overrides.get(key) if isinstance(raw_overrides, dict) else None
            if isinstance(value, dict):
                overrides.setdefault(port, {}).update({k: v for k, v in value.items() if v is not None})

    plan = {
        "profile": name,
        "label": spec.get("label", name),
        "targets": [],
        "focus": None,
        "arrangement": "single",
        "overrides": overrides,
        "saved": None,
    }

    if layout == "internal-only":
        if not internal:
            raise Problem("未检测到内置屏，无法切换到仅内屏")
        plan["targets"] = list(internal)
        plan["focus"] = internal[0] if spec.get("focus") != "none" else None
    elif layout == "external-only":
        if not external:
            raise Problem("未检测到外接屏，保留当前布局")
        plan["targets"] = list(external)
        if spec.get("focus", "external") == "external":
            plan["focus"] = external[0]
    elif layout == "extend":
        if not external:
            raise Problem("扩展桌面需要外接屏；当前只有内置屏")
        plan["targets"] = list(external) + list(internal)
        plan["arrangement"] = "extend"
        if spec.get("focus", "external") == "external":
            plan["focus"] = external[0]
        elif spec.get("focus") == "internal" and internal:
            plan["focus"] = internal[0]
    elif layout == "custom":
        blocks = saved_blocks if saved_blocks is not None else {}
        connected = set(by_port)
        entries = {port: block for port, block in blocks.items() if port in connected}
        if not entries:
            raise Problem("没有可套用的自定义布局：先运行 mycfg-display save 保存当前布局，并确保其中至少一块屏幕已连接")
        targets = [port for port, block in entries.items() if block.get("enabled", True)]
        if not targets:
            raise Problem("保存的自定义布局里没有启用的输出")
        plan["targets"] = targets
        plan["arrangement"] = "custom"
        plan["saved"] = entries
        focus_candidates = [port for port, block in entries.items() if block.get("focus") and port in targets]
        if focus_candidates:
            plan["focus"] = focus_candidates[0]
        else:
            enabled_now = [port for port in enabled_now if port in targets]
            plan["focus"] = plan["focus"] or (targets[0] if targets else None)
    else:
        raise Problem(f"未知布局类型：{layout}")

    if not plan["targets"]:
        raise Problem("目标布局没有可用输出，拒绝执行（避免全部黑屏）")
    for port in plan["targets"]:
        if port not in by_port:
            raise Problem(f"目标输出 {port} 当前未连接")
    if plan["focus"] not in plan["targets"]:
        plan["focus"] = plan["targets"][0] if plan["targets"] else None
    plan["disable"] = [port for port in enabled_now if port not in plan["targets"]]
    plan["enable"] = [port for port in plan["targets"] if port not in enabled_now]
    return plan


def detect_active(outputs, config, saved_blocks=None):
    """Best-effort name of the profile matching the live enabled set."""
    internal, external = split_roles(outputs, config)
    enabled = set(backend.enabled_ports(outputs))
    if enabled == set(internal) and internal:
        return "laptop" if profile_available("laptop", outputs, config)[0] else None
    if enabled == set(external) and external:
        return "external"
    if external and set(enabled) == set(internal + external):
        return "extend" if external else None
    if saved_blocks:
        saved_targets = {p for p, b in saved_blocks.items() if b.get("enabled", True) and p in {i["port"] for i in outputs}}
        if saved_targets and enabled == saved_targets and enabled != set(internal + external):
            return "custom"
    return None


def _capture_live(outputs):
    return {item["port"]: {
        "enabled": item["enabled"],
        "mode": item["current_mode"]["width"] if item["current_mode"] else None,
        "height": item["current_mode"]["height"] if item["current_mode"] else None,
        "mode_string": backend.format_mode(item["current_mode"]["width"], item["current_mode"]["height"], item["current_mode"]["refresh_mhz"]) if item["current_mode"] else None,
        "scale": item["scale"],
        "transform": item["transform"],
        "x": item["x"],
        "y": item["y"],
        "vrr": item["vrr_enabled"],
        "focused": item["focused"],
    } for item in outputs}


def _restore(backend_mod, initial, config, log):
    """Best-effort runtime rollback to the pre-apply snapshot."""
    try:
        live = backend_mod.by_port(backend_mod.snapshot())
    except Exception as error:  # noqa: BLE001 - rollback must not crash on its own error
        log(f"回滚读取状态失败：{error}")
        return False
    ok = True
    # Enable previously enabled outputs first so no output ever goes dark.
    for port, state in initial.items():
        if state["enabled"] and port in live and not live[port]["enabled"]:
            try:
                backend_mod.enable(port)
                backend_mod.wait_for(port, True)
            except Exception as error:  # noqa: BLE001
                ok = False
                log(f"回滚启用 {port} 失败：{error}")
    for port, state in initial.items():
        if port not in live or not state["enabled"]:
            continue
        try:
            item = backend_mod.by_port(backend_mod.snapshot()).get(port)
            if item is None or not item["enabled"]:
                continue
            if state["mode_string"]:
                if (item["width"], item["height"]) != (state["mode"], state["height"]):
                    wanted = backend_mod.match_mode(item, f"{state['mode']}x{state['height']}@{state['mode_string'].partition('@')[2]}")
                    if wanted:
                        backend_mod.set_mode(port, wanted)
                if state["scale"] and abs(item["scale"] - state["scale"]) > 0.001:
                    backend_mod.set_scale(port, state["scale"])
                if state["transform"] and item["transform"] != state["transform"] and state["transform"] in backend_mod.VALID_TRANSFORMS:
                    try:
                        backend_mod.set_transform(port, state["transform"])
                    except Problem:
                        pass
                if (item["x"], item["y"]) != (state["x"], state["y"]):
                    backend_mod.set_position(port, state["x"], state["y"])
        except Exception as error:  # noqa: BLE001
            ok = False
            log(f"回滚恢复 {port} 参数失败：{error}")
    # Finally re-disable outputs that were off before the failed apply, never all of them.
    try:
        live = backend_mod.by_port(backend_mod.snapshot())
    except Exception:
        return ok
    for port, state in initial.items():
        if state["enabled"] or port not in live or not live[port]["enabled"]:
            continue
        enabled = [p for p, item in live.items() if item["enabled"]]
        if len(enabled) <= 1:
            continue
        try:
            backend_mod.disable(port)
        except Exception as error:  # noqa: BLE001
            log(f"回滚关闭 {port} 失败：{error}")
    return ok


def apply_profile(name, config, *, persist=True, dry_run=False, saved_blocks=None,
                  log=None, layout=None, backend_mod=None):
    """Apply a profile through niri IPC, verify, and persist outputs.kdl.

    On any failure the runtime state is rolled back and outputs.kdl is only
    replaced after validation succeeds (layout.save_outputs is atomic).
    """
    backend_mod = backend_mod or backend
    if log is None:
        def log(message):
            print(message, file=sys.stderr)
    outputs = backend_mod.snapshot()
    plan = resolve(name, outputs, config, saved_blocks=saved_blocks)
    actions = []

    def do(action):
        actions.append(action)
        if not dry_run:
            log(f"动作：{action}")

    if dry_run:
        for port in plan["enable"]:
            do(f"启用 {port}")
        for port, params in plan["overrides"].items():
            for key, value in params.items():
                do(f"设置 {port} {key}={value}")
        if plan["arrangement"] == "extend":
            do(f"按逻辑宽度排列外接屏并置于内置屏左侧（焦点 {plan['focus']}）")
        elif plan["arrangement"] == "custom":
            do(f"按已保存布局套用 {sorted(plan['saved'])}")
        for port in plan["disable"]:
            do(f"关闭 {port}")
        if plan["focus"]:
            do(f"聚焦 {plan['focus']}")
        if persist:
            do("校验并写入 outputs.kdl")
        return {"profile": name, "label": plan["label"], "dry_run": True, "actions": actions, "plan_targets": plan["targets"]}

    initial = _capture_live(outputs)
    error = None
    try:
        # 1. Enable target outputs first; verify at least one target is lit before disabling anything.
        for port in plan["enable"]:
            backend_mod.enable(port)
            backend_mod.wait_for(port, True)
            do(f"启用 {port}")
        live = backend_mod.by_port(backend_mod.snapshot())
        lit_targets = [port for port in plan["targets"] if port in live and live[port]["enabled"]]
        if not lit_targets:
            raise Problem("目标布局没有成功点亮的输出，未关闭任何现有屏幕")

        # 2. Apply per-output overrides on targets.
        for port, params in plan["overrides"].items():
            if port not in plan["targets"]:
                continue
            item = backend_mod.by_port(backend_mod.snapshot()).get(port)
            if item is None or not item["enabled"]:
                continue
            if params.get("mode"):
                wanted = backend_mod.match_mode(item, str(params["mode"]))
                if wanted and (item["width"], item["height"], round(item["refresh"], 3)) != _mode_triplet(wanted):
                    backend_mod.set_mode(port, wanted)
                    do(f"设置 {port} 模式 {wanted}")
                    item = backend_mod.by_port(backend_mod.snapshot()).get(port)
                    _verify_mode(port, item, wanted)
            if params.get("scale") is not None:
                scale = backend_mod.validate_scale(params["scale"])
                if abs(item["scale"] - scale) > 0.001:
                    backend_mod.set_scale(port, scale)
                    do(f"设置 {port} 缩放 {scale}")
                    item = backend_mod.by_port(backend_mod.snapshot()).get(port)
                    if abs(item["scale"] - scale) > 0.001:
                        raise Problem(f"{port} 缩放未生效（期望 {scale}，实际 {item['scale']}）")
            if params.get("transform"):
                transform = backend_mod.validate_transform(params["transform"])
                if item["transform"] != transform:
                    backend_mod.set_transform(port, transform)
                    do(f"设置 {port} 旋转 {transform}")
                    item = backend_mod.by_port(backend_mod.snapshot()).get(port)
                    if item["transform"] != transform:
                        raise Problem(f"{port} 旋转未生效（期望 {transform}，实际 {item['transform']}）")
            if params.get("vrr") is not None:
                want = bool(params["vrr"])
                if item["vrr_enabled"] != want:
                    backend_mod.set_vrr(port, want)
                    do(f"设置 {port} VRR {'on' if want else 'off'}")
                    item = backend_mod.by_port(backend_mod.snapshot()).get(port)
                    if item["vrr_enabled"] != want:
                        raise Problem(f"{port} VRR 未生效")

        # 3. Arrangement.
        live = backend_mod.by_port(backend_mod.snapshot())
        if plan["arrangement"] == "extend":
            internal, external = split_roles([live[p] for p in live], config)
            external_lit = [p for p in sorted(external) if p in plan["targets"] and live[p]["enabled"]]
            x = 0
            for port in external_lit:
                item = live[port]
                if (item["x"], item["y"]) != (x, 0):
                    backend_mod.set_position(port, x, 0)
                    do(f"摆放 {port} → ({x}, 0)")
                x += item["logical_width"] or backend_mod.logical_size(item["width"], item["height"], item["scale"], item["transform"])[0]
            for port in internal:
                if port not in plan["targets"] or not live[port]["enabled"]:
                    continue
                item = live[port]
                if (item["x"], item["y"]) != (x, 0):
                    backend_mod.set_position(port, x, 0)
                    do(f"摆放 {port} → ({x}, 0)")
                x += item["logical_width"] or backend_mod.logical_size(item["width"], item["height"], item["scale"], item["transform"])[0]
            _verify_extend(backend_mod, config, plan["targets"])
        elif plan["arrangement"] == "custom":
            for port, block in (plan["saved"] or {}).items():
                item = live.get(port)
                if item is None or not item["enabled"]:
                    continue
                if block.get("mode"):
                    wanted = backend_mod.match_mode(item, str(block["mode"]))
                    if wanted and (item["width"], item["height"], round(item["refresh"], 3)) != _mode_triplet(wanted):
                        backend_mod.set_mode(port, wanted)
                        do(f"设置 {port} 模式 {wanted}")
                        item = backend_mod.by_port(backend_mod.snapshot()).get(port)
                        _verify_mode(port, item, wanted)
                if block.get("scale") is not None and abs(item["scale"] - float(block["scale"])) > 0.001:
                    scale = backend_mod.validate_scale(block["scale"])
                    backend_mod.set_scale(port, scale)
                    do(f"设置 {port} 缩放 {scale}")
                    item = backend_mod.by_port(backend_mod.snapshot()).get(port)
                if block.get("transform") and item["transform"] != block["transform"]:
                    transform = backend_mod.validate_transform(block["transform"])
                    backend_mod.set_transform(port, transform)
                    do(f"设置 {port} 旋转 {transform}")
                    item = backend_mod.by_port(backend_mod.snapshot()).get(port)
                    if item["transform"] != transform:
                        raise Problem(f"{port} 旋转未生效")
                if block.get("vrr") is not None and item["vrr_enabled"] != bool(block["vrr"]):
                    backend_mod.set_vrr(port, bool(block["vrr"]))
                    do(f"设置 {port} VRR {'on' if block['vrr'] else 'off'}")
                    item = backend_mod.by_port(backend_mod.snapshot()).get(port)
                if block.get("x") is not None and block.get("y") is not None:
                    if (item["x"], item["y"]) != (int(block["x"]), int(block["y"])):
                        backend_mod.set_position(port, int(block["x"]), int(block["y"]))
                        do(f"摆放 {port} → ({int(block['x'])}, {int(block['y'])})")
        else:
            # Single output layout: keep the only lit monitor at origin so stale offsets cannot strand the pointer.
            lit = [p for p in plan["targets"] if p in live and live[p]["enabled"]]
            if len(lit) == 1 and (live[lit[0]]["x"], live[lit[0]]["y"]) != (0, 0):
                backend_mod.set_position(lit[0], 0, 0)
                do(f"摆放 {lit[0]} → (0, 0)")

        # 4. Disable non-target outputs only after targets are verified lit.
        for port in plan["disable"]:
            live = backend_mod.by_port(backend_mod.snapshot())
            enabled = [p for p, item in live.items() if item["enabled"]]
            if port not in live or not live[port]["enabled"]:
                continue
            if len(enabled) <= 1:
                raise Problem(f"关闭 {port} 会让所有屏幕熄灭，已中止")
            backend_mod.disable(port)
            do(f"关闭 {port}")
            after = backend_mod.by_port(backend_mod.snapshot())
            if port in after and after[port]["enabled"]:
                raise Problem(f"关闭 {port} 未生效（niri 未报错但输出仍点亮）")

        # 5. Final verification: target set lit, non-target off, at least one output lit.
        final = backend_mod.snapshot()
        final_live = backend_mod.by_port(final)
        lit = [item["port"] for item in final if item["enabled"]]
        if not lit:
            raise Problem("应用后没有可用输出（已中止并回滚）")
        missing = [p for p in plan["targets"] if p not in final_live or not final_live[p]["enabled"]]
        if missing:
            raise Problem(f"目标输出未点亮：{', '.join(missing)}")
        extra = [p for p in plan["disable"] if p in final_live and final_live[p]["enabled"]]
        if extra:
            raise Problem(f"应关闭的输出仍在点亮：{', '.join(extra)}")

        # 6. Focus (best-effort: focus mismatch should not roll back a working layout).
        focus_ok = True
        if plan["focus"] and plan["focus"] in final_live and final_live[plan["focus"]]["enabled"]:
            try:
                backend_mod.focus(plan["focus"])
                after = backend_mod.snapshot()
                focus_now = next((item["port"] for item in after if item["focused"]), None)
                do(f"聚焦 {plan['focus']}")
                if focus_now and focus_now != plan["focus"]:
                    focus_ok = False
            except Problem as exc:
                focus_ok = False
                do(f"聚焦 {plan['focus']} 失败（不影响布局）：{exc}")
        else:
            focus_ok = False

        # 7. Persist snapshot (validated + atomic; failure rolls the runtime back).
        saved = None
        if persist:
            layout_mod = layout
            if layout_mod is None:
                import layout as layout_mod  # local import to keep module deps simple
            saved = layout_mod.save_outputs(final, focus_port=plan["focus"], config=config)
            do(f"保存布局 → {saved['path']}" + ("" if saved["changed"] else "（无变化）"))
    except Exception as exc:  # noqa: BLE001 - any failure must roll back and surface a Problem
        error = exc
        log(f"应用失败：{exc}；开始回滚")
        _restore(backend_mod, initial, config, log)
        if isinstance(exc, Problem):
            raise Problem(f"布局 {name} 应用失败并已回滚：{exc}") from exc
        raise Problem(f"布局 {name} 应用失败并已回滚：{exc!r}") from exc

    return {
        "profile": name,
        "label": plan["label"],
        "actions": actions,
        "outputs": backend_mod.snapshot(),
        "focus_ok": focus_ok,
        "saved": saved,
    }


def _mode_triplet(mode_string):
    text, _, rate = mode_string.partition("@")
    width, height = text.split("x", 1)
    return int(width), int(height), round(float(rate), 3)


def _verify_mode(port, item, wanted):
    if item is None or not item["enabled"]:
        raise Problem(f"{port} 设置模式后未点亮")
    want_w, want_h, want_r = _mode_triplet(wanted)
    if (item["width"], item["height"]) != (want_w, want_h) or abs(item["refresh"] - want_r) > 0.5:
        raise Problem(f"{port} 模式未生效（期望 {wanted}，实际 {item['width']}x{item['height']}@{item['refresh']:.3f}）")


def _verify_extend(backend_mod, config, targets):
    live = backend_mod.by_port(backend_mod.snapshot())
    internal, external = split_roles([live[p] for p in live if p in live], config)
    lit = sorted([p for p in external if p in targets and live[p]["enabled"]]) + sorted([p for p in internal if p in targets and live[p]["enabled"]])
    if len(lit) < 2:
        return
    first = live[lit[0]]
    if (first["x"], first["y"]) != (0, 0):
        raise Problem(f"扩展布局首位输出 {lit[0]} 不在 (0,0)")
    for left, right in zip(lit, lit[1:]):
        a, b = live[left], live[right]
        if b["x"] != a["x"] + a["logical_width"]:
            raise Problem(f"扩展布局未贴边：{left} 右边 {a['x'] + a['logical_width']} ≠ {right} 左边 {b['x']}")


def config_file():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return Path(base) / "mycfg-display/profiles.json"
