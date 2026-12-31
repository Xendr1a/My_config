"""outputs.kdl persistence: parse, render, validate with niri, backup and roll back.

Safety rules (from niri-display-layout skill and archived upstream tools):
- Never persist `off`: a saved-off output can leave no usable monitor at next boot.
- Regenerate from a fresh `niri msg --json outputs` snapshot, never from stale UI state.
- Validate the candidate with `niri validate --config <candidate>` BEFORE replacing the
  live file (`niri msg action load-config-file` is silent about parse errors).
- Keep the previous file as outputs.kdl.bak; abort if the file changed under us.
- Refuse to overwrite a hand-written file unless force=True.
"""
import os
import subprocess
import tempfile
from pathlib import Path

import backend
from backend import Problem

MANAGED_MARKERS = ("mycfg-display", "xendr1a/niri-displays")
HEADER = (
    "// 本文件由 mycfg-display 自动生成；改布局请用 mycfg-display apply/set/save，或编辑本文件后运行 niri validate。",
    "// 不保存关闭(off)状态：避免拔掉外接屏后一块可用的输出都没有。",
    "// 开机焦点按 focus-at-startup 出现的先后决定：接了外接屏落在主屏，没接落在内置屏。",
)


def outputs_path():
    override = os.environ.get("MYCFG_DISPLAY_OUTPUTS")
    if override:
        return Path(override)
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return Path(base) / "niri" / "outputs.kdl"


def _is_internal(port, config):
    if config and isinstance(config.get("internal_ports"), list):
        prefixes = tuple(str(p) for p in config["internal_ports"])
    else:
        prefixes = backend.INTERNAL_PREFIXES
    return port.startswith(prefixes)


def parse_blocks(text):
    """Parse output blocks from outputs.kdl into {port: fields}."""
    import re
    blocks = {}
    if not isinstance(text, str):
        return blocks
    for match in re.finditer(r'output\s+"([^"]+)"\s*\{([^{}]*)\}', text):
        port = match.group(1)
        body = match.group(2)
        block = {}
        mode = re.search(r'\bmode\s+"([^"]+)"', body)
        if mode:
            block["mode"] = mode.group(1)
        scale = re.search(r'\bscale\s+([0-9]+(?:\.[0-9]+)?)', body)
        if scale:
            block["scale"] = float(scale.group(1))
        transform = re.search(r'\btransform\s+"([^"]+)"', body)
        if transform:
            block["transform"] = transform.group(1)
        pos = re.search(r'\bposition\s+x\s*=\s*(-?\d+)\s+y\s*=\s*(-?\d+)', body)
        if pos:
            block["x"] = int(pos.group(1))
            block["y"] = int(pos.group(2))
        if re.search(r'\bvariable-refresh-rate\b', body):
            block["vrr"] = True
        if re.search(r'\bfocus-at-startup\b', body):
            block["focus"] = True
        blocks[port] = block
    return blocks


def load_blocks(path=None):
    path = Path(path) if path else outputs_path()
    try:
        return parse_blocks(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except OSError as error:
        raise Problem(f"无法读取 {path}：{error}") from error


def _render_block(port, block, focus):
    lines = [f'output "{port}" {{']
    if block.get("mode"):
        lines.append(f'    mode "{block["mode"]}"')
    if block.get("scale") is not None:
        lines.append(f'    scale {backend.format_scale(block["scale"])}')
    if block.get("transform"):
        lines.append(f'    transform "{block["transform"]}"')
    if block.get("x") is not None and block.get("y") is not None:
        lines.append(f'    position x={int(block["x"])} y={int(block["y"])}')
    if block.get("vrr"):
        lines.append("    variable-refresh-rate")
    if focus:
        lines.append("    focus-at-startup")
    lines.append("}")
    return lines


def render(snapshot, previous_text=None, focus_port=None, config=None):
    """Render outputs.kdl from a fresh snapshot, preserving suspended/disconnected blocks."""
    existing = parse_blocks(previous_text or "")
    by_port = backend.by_port(snapshot)
    lit = [item["port"] for item in snapshot if item["enabled"]]
    if not lit:
        raise Problem("当前没有点亮任何输出，拒绝写入空布局")
    internal = [item["port"] for item in snapshot if _is_internal(item["port"], config)]
    internal_lit = [p for p in internal if p in lit]
    external_lit = [p for p in lit if p not in internal]

    primary = focus_port if focus_port in lit else None
    if primary is None:
        primary = external_lit[0] if external_lit else lit[0]
    focus_flags = set(internal_lit)
    focus_flags.add(primary)

    entries = {}
    for item in snapshot:
        port = item["port"]
        if item["enabled"] and item["current_mode"]:
            entries[port] = {
                "mode": backend.format_mode(item["width"], item["height"], item["current_mode"]["refresh_mhz"]),
                "scale": item["scale"],
                "transform": item["transform"],
                "x": item["x"],
                "y": item["y"],
                "vrr": item["vrr_enabled"],
                "focus": port in focus_flags,
                "_connected": True,
                "_lit": True,
            }
        else:
            old = existing.get(port, {})
            block = {k: old[k] for k in ("mode", "scale", "transform", "x", "y", "vrr") if k in old}
            block["focus"] = port in focus_flags or bool(old.get("focus"))
            block["_connected"] = True
            block["_lit"] = False
            entries[port] = block
    for port, old in existing.items():
        if port in entries:
            continue
        block = {k: old[k] for k in ("mode", "scale", "transform", "x", "y", "vrr") if k in old}
        block["focus"] = bool(old.get("focus")) or _is_internal(port, config)
        block["_connected"] = False
        block["_lit"] = False
        entries[port] = block

    def rank(item):
        port, block = item
        if port == primary:
            return (0, port)
        if port in internal:
            return (1, port)
        if block["_connected"]:
            return (2, port)
        return (3, port)

    ordered = sorted(entries.items(), key=rank)
    lines = list(HEADER) + [""]
    for port, block in ordered:
        # Never persist a bare empty block with no information.
        if not any(k in block for k in ("mode", "scale", "transform", "x", "y")) and not block.get("focus"):
            continue
        if not block["_lit"] and not block["_connected"]:
            # keep offline blocks only if they carry layout information
            if not any(k in block for k in ("mode", "scale", "transform", "x", "y")):
                continue
        lines.extend(_render_block(port, block, block.get("focus")))
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def default_validate(path):
    try:
        result = subprocess.run([backend.niri_binary(), "validate", "--config", str(path)],
                                capture_output=True, text=True, encoding="utf-8", errors="replace",
                                timeout=10, env=backend._env())
    except OSError as error:
        return 127, f"无法执行 niri validate：{error}"
    except subprocess.TimeoutExpired:
        return 124, "niri validate 超时"
    if result.returncode == 0:
        return 0, ""
    message = "\n".join(line for line in (result.stderr or "").splitlines() if line.strip())[:600]
    return result.returncode, message or "niri validate 失败"


def _atomic_write(path, text, mode=None):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=f".{path.name}.tmp-", dir=path.parent)
    temp = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        if mode is not None:
            os.chmod(temp, mode)
        os.replace(temp, path)
    except Exception:
        try:
            temp.unlink()
        except OSError:
            pass
        raise


def save_outputs(snapshot, focus_port=None, config=None, outputs_path_arg=None, force=False, validate_fn=None):
    """Validate and atomically persist the snapshot; keeps previous file as .bak."""
    path = Path(outputs_path_arg) if outputs_path_arg else outputs_path()
    if path.is_symlink():
        raise Problem(f"{path} 是符号链接，拒绝自动写入")
    previous_text = None
    previous_mode = 0o644
    if path.exists():
        try:
            previous_text = path.read_text(encoding="utf-8")
            previous_mode = path.stat().st_mode & 0o777
        except OSError as error:
            raise Problem(f"无法读取 {path}：{error}") from error
        if previous_text.strip() and not any(marker in previous_text for marker in MANAGED_MARKERS):
            if not force:
                raise Problem(f"{path} 不是本工具生成的文件，拒绝覆盖；先备份并移走，或加 --force")
    new_text = render(snapshot, previous_text, focus_port=focus_port, config=config)
    if previous_text == new_text:
        return {"changed": False, "path": str(path), "backup": str(path) + ".bak"}
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, candidate_name = tempfile.mkstemp(prefix=f".{path.name}.cand-", suffix=".kdl", dir=path.parent)
    candidate = Path(candidate_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(new_text)
            fh.flush()
            os.fsync(fh.fileno())
        validate = validate_fn or default_validate
        code, message = validate(candidate)
        if code != 0:
            raise Problem(f"生成的 outputs.kdl 未通过 niri validate，保留原文件：{message}")
        # Abort if another program wrote the file between our read and now.
        current = path.read_text(encoding="utf-8") if path.exists() else None
        if current != previous_text:
            raise Problem(f"{path} 在写入前被其他程序修改，已放弃写入；请重新运行")
        if previous_text is not None:
            backup = Path(str(path) + ".bak")
            _atomic_write(backup, previous_text, 0o600)
        os.chmod(candidate, previous_mode)
        os.replace(candidate, path)
    except Exception:
        try:
            candidate.unlink()
        except OSError:
            pass
        raise
    return {"changed": True, "path": str(path), "backup": str(path) + ".bak", "bytes": len(new_text.encode("utf-8"))}
