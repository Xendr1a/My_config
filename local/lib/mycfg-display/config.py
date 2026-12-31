"""Config Manager: paths, atomic persistence, backups, locks and profile store IO."""
import contextlib
import copy
import fcntl
import json
import os
import stat
import tempfile
from pathlib import Path

from log import state_dir, log_path

MAX_CONFIG_BYTES = 512 * 1024
NAME_RE = __import__("re").compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,39}$")


class Problem(Exception):
    pass


def config_home():
    return Path(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"))


def config_file():
    override = os.environ.get("MYCFG_DISPLAY_CONFIG")
    if override:
        return Path(override)
    return config_home() / "mycfg-display/profiles.json"


def default_profiles_file():
    return Path(__file__).resolve().parents[2] / "share/mycfg-display/default-profiles.json"


def pending_file():
    return state_dir() / "pending.json"


def hotplug_state_file():
    return state_dir() / "hotplug-state.json"


def apply_marker_file():
    return state_dir() / "last-apply.json"


def lid_state_file():
    return state_dir() / "lid-state.json"


def daemon_lock_file():
    return state_dir() / "daemon.lock"


def daemon_pid_file():
    return state_dir() / "daemon.pid"


def default_store():
    path = default_profiles_file()
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise Problem(f"无法读取默认配置文件 {path}：{error}") from error


def read_json(path, default=None):
    path = Path(path)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return default
    except OSError as error:
        raise Problem(f"无法读取 {path}：{error}") from error
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise Problem(f"{path} 不是普通文件")
        with os.fdopen(fd, "rb") as fh:
            data = fh.read(MAX_CONFIG_BYTES + 1)
    except OSError as error:
        raise Problem(f"无法读取 {path}：{error}") from error
    if len(data) > MAX_CONFIG_BYTES:
        raise Problem(f"{path} 过大（超过 {MAX_CONFIG_BYTES} 字节）")
    try:
        value = json.loads(data.decode("utf-8"))
    except (UnicodeError, ValueError) as error:
        raise Problem(f"{path} 不是有效 JSON：{error}") from error
    return value


def atomic_write(path, text, mode=0o600, backup=False):
    path = Path(path)
    if path.is_symlink():
        raise Problem(f"{path} 是符号链接，拒绝自动写入")
    path.parent.mkdir(parents=True, exist_ok=True)
    previous = None
    previous_mode = mode
    if path.exists():
        try:
            previous = path.read_text(encoding="utf-8")
            previous_mode = path.stat().st_mode & 0o777
        except OSError as error:
            raise Problem(f"无法读取 {path}：{error}") from error
    fd, name = tempfile.mkstemp(prefix=f".{path.name}.tmp-", dir=path.parent)
    staged = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(staged, mode if previous is None else previous_mode)
        if backup and previous is not None:
            bak = Path(str(path) + ".bak")
            bfd, bname = tempfile.mkstemp(prefix=f".{path.name}.bak-", dir=path.parent)
            bstaged = Path(bname)
            try:
                with os.fdopen(bfd, "w", encoding="utf-8") as bfh:
                    bfh.write(previous)
                    bfh.flush()
                    os.fsync(bfh.fileno())
                os.chmod(bstaged, 0o600)
                os.replace(bstaged, bak)
            except Exception:
                bstaged.unlink(missing_ok=True)
                raise
        if path.exists() and path.read_text(encoding="utf-8") != previous:
            raise Problem(f"{path} 在写入期间被其他程序修改，已放弃写入")
        os.replace(staged, path)
    except Exception:
        staged.unlink(missing_ok=True)
        raise


def write_json(path, data, backup=False, mode=0o600):
    try:
        text = json.dumps(data, ensure_ascii=False, indent=2, sort_keys=False) + "\n"
    except (TypeError, ValueError) as error:
        raise Problem(f"无法序列化配置：{error}") from error
    atomic_write(path, text, mode=mode, backup=backup)


def load_store(create=False, monitors=None):
    path = config_file()
    raw = read_json(path)
    if raw is None:
        store = default_store()
        if create:
            save_store(store, backup=False)
        return store
    store = validate_store(raw, path)
    if create and store.get("profiles", {}).get("custom", {}).get("kind") == "fixed" \
            and not store["profiles"]["custom"].get("outputs") and monitors:
        from layout import layout_from_monitors
        store["profiles"]["custom"]["outputs"] = layout_from_monitors(monitors)
        save_store(store, backup=True)
    return store


def validate_store(store, source="profiles.json"):
    if not isinstance(store, dict):
        raise Problem(f"{source} 必须是 JSON 对象")
    defaults = default_store()
    store = copy.deepcopy(store)
    store.setdefault("version", 1)
    store.setdefault("active", None)
    store.setdefault("internal_prefixes", defaults.get("internal_prefixes", ["eDP-", "LVDS-", "DSI-"]))
    if not isinstance(store["internal_prefixes"], list) or not all(isinstance(p, str) and p for p in store["internal_prefixes"]):
        raise Problem(f"{source} 的 internal_prefixes 必须是字符串列表")
    hotplug = defaults.get("hotplug", {})
    if isinstance(store.get("hotplug"), dict):
        hotplug = {**hotplug, **store["hotplug"]}
    store["hotplug"] = hotplug
    profiles = store.get("profiles")
    if not isinstance(profiles, dict):
        raise Problem(f"{source} 缺少 profiles 对象")
    for name, spec in profiles.items():
        if not isinstance(name, str) or not NAME_RE.match(name):
            raise Problem(f"{source} 含非法方案名：{name!r}")
        if not isinstance(spec, dict):
            raise Problem(f"{source} 方案 {name} 必须是对象")
        if not isinstance(spec.get("label"), str) or not spec["label"].strip():
            raise Problem(f"{source} 方案 {name} 缺少 label")
        if spec.get("kind") not in ("internal-only", "external-only", "extend", "mirror", "fixed"):
            raise Problem(f"{source} 方案 {name} 的 kind 无效：{spec.get('kind')!r}")
        if spec.get("kind") == "fixed" and not isinstance(spec.get("outputs", {}), dict):
            raise Problem(f"{source} 方案 {name} 的 outputs 必须是对象")
        if "overrides" in spec and not isinstance(spec["overrides"], dict):
            raise Problem(f"{source} 方案 {name} 的 overrides 必须是对象")
    if store.get("active") is not None and store["active"] not in profiles:
        store["active"] = None
    return store


def save_store(store, backup=True):
    store = validate_store(store, "profiles.json")
    write_json(config_file(), store, backup=backup)
    return store


def export_store(store, path):
    write_json(Path(path), store, backup=False, mode=0o600)
    return str(path)


def import_store(path, *, merge=False):
    raw = read_json(Path(path))
    if raw is None:
        raise Problem(f"找不到导入文件：{path}")
    incoming = validate_store(raw, str(path))
    if not merge:
        return incoming
    store = load_store()
    store["profiles"].update(incoming["profiles"])
    store["internal_prefixes"] = incoming.get("internal_prefixes", store["internal_prefixes"])
    store["hotplug"] = {**store.get("hotplug", {}), **incoming.get("hotplug", {})}
    return validate_store(store, "merged profiles.json")


@contextlib.contextmanager
def file_lock(path, nonblocking=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(path, "a+", encoding="utf-8")
    try:
        flags = fcntl.LOCK_EX | (fcntl.LOCK_NB if nonblocking else 0)
        fcntl.flock(handle.fileno(), flags)
    except OSError:
        handle.close()
        raise Problem(f"已有另一个 mycfg-display 进程持锁：{path}")
    try:
        yield handle
    finally:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()


def daemon_running():
    lock = daemon_lock_file()
    try:
        with file_lock(lock, nonblocking=True):
            return False
    except Problem:
        return True


def paths_summary():
    return {
        "config": str(config_file()),
        "state": str(state_dir()),
        "pending": str(pending_file()),
        "log": str(log_path()),
        "hypr_config": str(config_home() / "hypr/monitors.lua"),
    }
