"""微双开 · 核心逻辑。

只做一件事：让已经运行的微信（或尚未运行的微信）再开第二个独立实例。
纯本地实现，不联网、不读写微信数据、不注入微信进程。
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import json
import logging
import os
import subprocess
import sys
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable, Optional

APP_NAME = "微双开"
APP_VERSION = "1.3.0"
MAX_INSTANCES = 2
LAUNCH_TIMEOUT = 14.0

LOG = logging.getLogger("wechatduo")

# 用户可在「设置」面板里改的开关项（均为布尔值，只保存在本机）
SETTING_DEFAULTS = {
    "autostart": False,          # 开机自动启动
    "remember_position": True,   # 记住窗口位置
    "auto_launch": False,        # 打开即双开（已有一个微信时）
    "sound_on": True,            # 完成提示音
    "close_to_tray": True,       # 点关闭时收进系统托盘而不是退出
}

# --------------------------------------------------------------------------
# 路径与常量
# --------------------------------------------------------------------------
def _config_root() -> Path:
    override = os.environ.get("WECHATDUO_CONFIG_DIR")
    base = Path(override) if override else Path(os.environ.get("APPDATA") or Path.home()) / "WeChatDuo"
    return base


CONFIG_DIR = _config_root()
CONFIG_FILE = CONFIG_DIR / "config.json"
LOG_FILE = CONFIG_DIR / "app.log"


def setup_logging() -> None:
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        handler = logging.FileHandler(LOG_FILE, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
        LOG.addHandler(handler)
        LOG.setLevel(logging.INFO)
    except OSError:
        pass


# --------------------------------------------------------------------------
# 异常
# --------------------------------------------------------------------------
class DuoError(Exception):
    def __init__(self, code: str, message: str, detail: str = ""):
        super().__init__(message)
        self.code = code
        self.message = message
        self.detail = detail


# --------------------------------------------------------------------------
# 数据结构
# --------------------------------------------------------------------------
@dataclass
class Install:
    found: bool = False
    path: str = ""
    version: str = ""
    kind: str = ""          # weixin (4.x) / wechat (3.x)
    source: str = ""        # config / running / registry / common
    custom: bool = False    # 是否由用户手动指定

    @property
    def edition(self) -> str:
        if self.kind == "weixin":
            return "微信 4.x 桌面版"
        if self.kind == "wechat":
            return "微信 3.x 桌面版"
        return "微信桌面版"

    def to_dict(self) -> dict:
        data = asdict(self)
        data["edition"] = self.edition
        return data


# --------------------------------------------------------------------------
# Win32 绑定
# --------------------------------------------------------------------------
_user32 = ctypes.WinDLL("user32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
_version = ctypes.WinDLL("version", use_last_error=True)

_kernel32.CreateMutexW.restype = wt.HANDLE
_kernel32.CreateMutexW.argtypes = [wt.LPVOID, wt.BOOL, wt.LPCWSTR]
_kernel32.CloseHandle.argtypes = [wt.HANDLE]
_kernel32.CloseHandle.restype = wt.BOOL
_kernel32.LocalFree.argtypes = [ctypes.c_void_p]
_kernel32.LocalFree.restype = ctypes.c_void_p
_kernel32.OpenProcess.restype = wt.HANDLE
_kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
_kernel32.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)]
_kernel32.QueryFullProcessImageNameW.restype = wt.BOOL

_advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
    wt.LPCWSTR, wt.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wt.ULONG)
]
_advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wt.BOOL
_advapi32.GetSecurityDescriptorDacl.argtypes = [
    ctypes.c_void_p, ctypes.POINTER(wt.BOOL), ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wt.BOOL)
]
_advapi32.GetSecurityDescriptorDacl.restype = wt.BOOL
_advapi32.GetSecurityInfo.argtypes = [
    wt.HANDLE, ctypes.c_int, wt.DWORD, ctypes.c_void_p, ctypes.c_void_p,
    ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p),
]
_advapi32.GetSecurityInfo.restype = wt.DWORD
_advapi32.SetSecurityInfo.argtypes = [
    wt.HANDLE, ctypes.c_int, wt.DWORD, ctypes.c_void_p, ctypes.c_void_p,
    ctypes.c_void_p, ctypes.c_void_p,
]
_advapi32.SetSecurityInfo.restype = wt.DWORD

_user32.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
_user32.GetClassNameW.restype = ctypes.c_int
_user32.GetWindowTextLengthW.argtypes = [wt.HWND]
_user32.GetWindowTextLengthW.restype = ctypes.c_int
_user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
_user32.GetWindowTextW.restype = ctypes.c_int
_user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
_user32.GetWindowThreadProcessId.restype = wt.DWORD
_user32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
_user32.GetWindowRect.restype = wt.BOOL
_user32.IsWindowVisible.argtypes = [wt.HWND]
_user32.IsWindowVisible.restype = wt.BOOL
_user32.EnumWindows.argtypes = [ctypes.c_void_p, wt.LPARAM]
_user32.EnumWindows.restype = wt.BOOL
_user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
_user32.ShowWindow.restype = wt.BOOL
_user32.SetForegroundWindow.argtypes = [wt.HWND]
_user32.SetForegroundWindow.restype = wt.BOOL
_user32.FindWindowW.argtypes = [wt.LPCWSTR, wt.LPCWSTR]
_user32.FindWindowW.restype = wt.HWND
_kernel32.GetLogicalDrives.restype = wt.DWORD
_kernel32.GetDriveTypeW.argtypes = [wt.LPCWSTR]
_kernel32.GetDriveTypeW.restype = wt.UINT

_version.GetFileVersionInfoSizeW.argtypes = [wt.LPCWSTR, ctypes.POINTER(wt.DWORD)]
_version.GetFileVersionInfoSizeW.restype = wt.DWORD
_version.GetFileVersionInfoW.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD, wt.LPVOID]
_version.GetFileVersionInfoW.restype = wt.BOOL
_version.VerQueryValueW.argtypes = [wt.LPVOID, wt.LPCWSTR, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wt.UINT)]
_version.VerQueryValueW.restype = wt.BOOL

_ENUM_WINDOWS_PROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

_SE_KERNEL_OBJECT = 6
_DACL_SECURITY_INFORMATION = 4
_ERROR_ALREADY_EXISTS = 183

_MUTEX_BY_KIND = {
    "weixin": "XWeChat_XWEB_Instance_Identity_Mutex_Name",
    "wechat": "_WeChat_App_Instance_Identity_Mutex_Name",
}

_EXE_NAMES = ("weixin.exe", "wechat.exe")

# 枚举顶层窗口时只关心标题为这两个值的微信窗口，并靠 PID 去重。
_WEIXIN_TITLES = {"微信", "weixin"}
_LEGACY_CLASSES = {"wechatmainwndforpc", "wechatloginwndforpc"}


# --------------------------------------------------------------------------
# 窗口与实例发现
# --------------------------------------------------------------------------
class _WindowInfo:
    __slots__ = ("hwnd", "pid", "title", "cls", "visible", "rect")

    def __init__(self, hwnd: int, pid: int, title: str, cls: str, visible: bool, rect: tuple[int, int, int, int]):
        self.hwnd = hwnd
        self.pid = pid
        self.title = title
        self.cls = cls
        self.visible = visible
        self.rect = rect


def _enum_wechat_windows() -> list[_WindowInfo]:
    """枚举微信顶层窗口（含最小化到托盘、不可见的窗口）。"""
    found: list[_WindowInfo] = []

    def _callback(hwnd, _lparam):
        cls_buf = ctypes.create_unicode_buffer(128)
        _user32.GetClassNameW(hwnd, cls_buf, 128)
        cls = cls_buf.value
        cls_low = cls.lower()

        is_weixin_class = "qwindow" in cls_low
        is_legacy_class = cls_low in _LEGACY_CLASSES
        if not (is_weixin_class or is_legacy_class):
            return True

        length = _user32.GetWindowTextLengthW(hwnd)
        title_buf = ctypes.create_unicode_buffer(length + 1)
        _user32.GetWindowTextW(hwnd, title_buf, length + 1)
        title = title_buf.value

        if is_weixin_class and title.lower() not in _WEIXIN_TITLES:
            return True
        if is_legacy_class and not title:
            return True

        pid = wt.DWORD(0)
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        rect = wt.RECT()
        _user32.GetWindowRect(hwnd, ctypes.byref(rect))
        found.append(_WindowInfo(
            hwnd=int(hwnd),
            pid=int(pid.value),
            title=title,
            cls=cls,
            visible=bool(_user32.IsWindowVisible(hwnd)),
            rect=(rect.left, rect.top, rect.right, rect.bottom),
        ))
        return True

    _user32.EnumWindows(_ENUM_WINDOWS_PROC(_callback), 0)
    return found


def instance_pids() -> list[int]:
    """当前正在运行的微信实例 PID 列表（每个实例只计一次）。"""
    pids = {w.pid for w in _enum_wechat_windows() if w.pid}
    return sorted(pids)


def _pick_main_window(windows: list[_WindowInfo], pid: int) -> Optional[_WindowInfo]:
    candidate = [w for w in windows if w.pid == pid and w.title == "微信"]
    if not candidate:
        candidate = [w for w in windows if w.pid == pid]
    if not candidate:
        return None
    visible = [w for w in candidate if w.visible]
    return (visible or candidate)[0]


def _path_from_window_pid(pid: int) -> str:
    handle = _kernel32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wt.DWORD(1024)
        if _kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return buf.value
        return ""
    finally:
        _kernel32.CloseHandle(handle)


def _is_wechat_exe(path: str | os.PathLike) -> bool:
    p = str(path)
    if not p or not os.path.isfile(p):
        return False
    return os.path.basename(p).lower() in _EXE_NAMES


def _kind_for_path(path: str | os.PathLike) -> str:
    return "weixin" if os.path.basename(str(path)).lower() == "weixin.exe" else "wechat"


def _mtime(path: str | os.PathLike) -> float:
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0.0


# --------------------------------------------------------------------------
# 版本与安装位置检测
# --------------------------------------------------------------------------
def _file_version(path: str) -> str:
    try:
        handle = wt.DWORD(0)
        size = _version.GetFileVersionInfoSizeW(path, ctypes.byref(handle))
        if not size:
            return ""
        buf = ctypes.create_string_buffer(size)
        if not _version.GetFileVersionInfoW(path, 0, size, buf):
            return ""
        ptr = ctypes.c_void_p()
        length = wt.UINT(0)
        if not _version.VerQueryValueW(buf, "\\", ctypes.byref(ptr), ctypes.byref(length)) or not ptr.value:
            return ""
        # VS_FIXEDFILEINFO: dwProductVersionMS @ +16, dwProductVersionLS @ +20
        ms = ctypes.c_uint32.from_address(ptr.value + 16).value
        ls = ctypes.c_uint32.from_address(ptr.value + 20).value
        parts = (ms >> 16, ms & 0xFFFF, ls >> 16, ls & 0xFFFF)
        if not any(parts):
            return ""
        text = ".".join(str(x) for x in parts)
        return text
    except Exception:  # noqa: BLE001 - 版本读取失败不应影响主流程
        return ""


def _version_from_dirs(exe_path: str) -> str:
    try:
        parent = os.path.dirname(exe_path)
        candidates = []
        for name in os.listdir(parent):
            full = os.path.join(parent, name)
            if os.path.isdir(full) and name and name[0].isdigit() and name.count(".") >= 2:
                candidates.append(name)
        if not candidates:
            return ""

        def _key(v: str):
            try:
                return tuple(int(x) for x in v.split("."))
            except ValueError:
                return (0,)

        return max(candidates, key=_key)
    except OSError:
        return ""


def _query_registry_install() -> Optional[str]:
    try:
        import winreg
    except ImportError:
        return None

    def _value(root, subkey: str, names: tuple[str, ...]) -> Optional[str]:
        try:
            with winreg.OpenKey(root, subkey) as key:
                for name in names:
                    try:
                        val, _ = winreg.QueryValueEx(key, name)
                    except OSError:
                        continue
                    if not isinstance(val, str) or not val.strip():
                        continue
                    candidate = val.strip().strip('"').split(",")[0].strip('"')
                    if candidate.lower().endswith(".exe"):
                        if _is_wechat_exe(candidate):
                            return candidate
                    else:
                        for exe in ("Weixin.exe", "WeChat.exe"):
                            p = os.path.join(candidate, exe)
                            if _is_wechat_exe(p):
                                return p
        except OSError:
            return None
        return None

    hkcu, hklm = winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE
    # 1) 官方安装信息（HKCU\Software\Tencent\Weixin InstallPath 最直接）
    for root, sub in (
        (hkcu, r"SOFTWARE\Tencent\Weixin"),
        (hkcu, r"SOFTWARE\Tencent\WeChat"),
        (hklm, r"SOFTWARE\Tencent\Weixin"),
        (hklm, r"SOFTWARE\WOW6432Node\Tencent\Weixin"),
        (hklm, r"SOFTWARE\Tencent\WeChat"),
        (hklm, r"SOFTWARE\WOW6432Node\Tencent\WeChat"),
    ):
        hit = _value(root, sub, ("InstallPath", "InstallDir", "InstallLocation", "Path"))
        if hit:
            return hit

    # 2) 卸载信息（DisplayIcon / InstallLocation）
    uninstall_roots = (
        (hkcu, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (hklm, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (hklm, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
    )
    for root, sub in uninstall_roots:
        for name in ("Weixin", "WeChat", "微信"):
            hit = _value(root, sub + "\\" + name, ("DisplayIcon", "InstallLocation", "UninstallString"))
            if hit:
                return hit
    return None


def _candidate_paths() -> list[str]:
    drives = []
    try:
        mask = _kernel32.GetLogicalDrives()
        for i in range(26):
            if mask & (1 << i):
                root = chr(ord("A") + i) + ":\\"
                if _kernel32.GetDriveTypeW(root) == 3:  # DRIVE_FIXED，仅扫描本地固定磁盘
                    drives.append(root)
    except Exception:  # noqa: BLE001
        drives = ["C:\\", "D:\\"]

    rels = []
    for base in ("Program Files", "Program Files (x86)", "Tencent", os.path.join("Program Files", "Tencent"), os.path.join("Program Files (x86)", "Tencent")):
        for product in ("Weixin", "WeChat"):
            rels.append(os.path.join(base, product, product + ".exe"))
            rels.append(os.path.join(base, product, "Weixin.exe" if product == "Weixin" else "WeChat.exe"))
    out = []
    for drive in drives:
        for rel in rels:
            p = os.path.join(drive, rel)
            if p not in out:
                out.append(p)
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        for product in ("Weixin", "WeChat"):
            out.append(os.path.join(local_app, "Tencent", product, product + ".exe"))
    return out


def discover_install(custom_path: str = "") -> Install:
    """按 自定义路径 → 运行中实例 → 注册表 → 常见目录 的顺序定位微信。"""
    if custom_path and _is_wechat_exe(custom_path):
        return Install(True, os.path.normpath(custom_path), "", _kind_for_path(custom_path), "config", True)

    windows = [w for w in _enum_wechat_windows() if w.title == "微信"]
    for win in sorted(windows, key=lambda w: (not w.visible, w.pid)):
        path = _path_from_window_pid(win.pid)
        if path and _is_wechat_exe(path):
            return Install(True, os.path.normpath(path), "", _kind_for_path(path), "running", False)

    reg_path = _query_registry_install()
    if reg_path and _is_wechat_exe(reg_path):
        return Install(True, os.path.normpath(reg_path), "", _kind_for_path(reg_path), "registry", False)

    for candidate in _candidate_paths():
        if _is_wechat_exe(candidate):
            return Install(True, os.path.normpath(candidate), "", _kind_for_path(candidate), "common", False)

    return Install()


# --------------------------------------------------------------------------
# 配置持久化
# --------------------------------------------------------------------------
_config_lock = threading.RLock()


def _read_config_unlocked() -> dict:
    try:
        with CONFIG_FILE.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
            if isinstance(data, dict):
                return data
    except (OSError, ValueError):
        pass
    return {}


def _write_config_unlocked(data: dict) -> None:
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        tmp = CONFIG_FILE.with_suffix(".tmp")
        with tmp.open("w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, CONFIG_FILE)
    except OSError as exc:
        LOG.warning("保存配置失败: %s", exc)


def load_config() -> dict:
    with _config_lock:
        return _read_config_unlocked()


def save_config(data: dict) -> None:
    with _config_lock:
        _write_config_unlocked(data)


def get_options(cfg: Optional[dict] = None) -> dict:
    """返回设置开关的当前值（缺失或类型不对时回退到默认值）。"""
    data = cfg if cfg is not None else load_config()
    out = {}
    for key, default in SETTING_DEFAULTS.items():
        value = data.get(key, default)
        out[key] = value if isinstance(value, bool) else default
    return out


# --------------------------------------------------------------------------
# 开机自动启动（当前用户，无需管理员权限）
# --------------------------------------------------------------------------
_RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
_RUN_VALUE_NAME = "WeChatDuo"


def autostart_command() -> str:
    """当前运行形态对应的开机启动命令：打包版指向 exe，源码运行指向 pythonw + app.py。"""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    exe = Path(sys.executable)
    pythonw = exe.with_name("pythonw.exe")
    interpreter = pythonw if pythonw.is_file() else exe
    entry = Path(__file__).resolve().parent / "app.py"
    return f'"{interpreter}" "{entry}"'


def is_autostart_enabled() -> bool:
    try:
        import winreg
    except ImportError:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY_PATH) as key:
            value, _ = winreg.QueryValueEx(key, _RUN_VALUE_NAME)
            return bool(str(value).strip())
    except OSError:
        return False


def set_autostart(enabled: bool) -> bool:
    """写入/删除当前用户的 Run 启动项，返回是否达到期望状态。"""
    try:
        import winreg
    except ImportError:
        return False
    try:
        with winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER, _RUN_KEY_PATH, 0, winreg.KEY_SET_VALUE | winreg.KEY_QUERY_VALUE
        ) as key:
            if enabled:
                winreg.SetValueEx(key, _RUN_VALUE_NAME, 0, winreg.REG_SZ, autostart_command())
            else:
                try:
                    winreg.DeleteValue(key, _RUN_VALUE_NAME)
                except FileNotFoundError:
                    pass
    except OSError as exc:
        LOG.warning("写入开机启动项失败: %s", exc)
        return False
    ok = is_autostart_enabled() == bool(enabled)
    if ok:
        LOG.info("开机自启动已%s（%s）", "开启" if enabled else "关闭", autostart_command() if enabled else _RUN_VALUE_NAME)
    return ok


# --------------------------------------------------------------------------
# 提示音
# --------------------------------------------------------------------------
def asset_path(relative: str) -> Path:
    """资源路径：源码运行时位于项目目录，打包后位于 PyInstaller 的 _internal / _MEIPASS。"""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return Path(base) / relative
    return Path(__file__).resolve().parent / relative


def play_complete_sound() -> bool:
    """异步播放一声轻柔的完成提示音；播放失败不影响主流程。"""
    try:
        import winsound
    except ImportError:
        return False
    try:
        wav = asset_path(os.path.join("assets", "sounds", "complete.wav"))
        if wav.is_file():
            winsound.PlaySound(str(wav), winsound.SND_FILENAME | winsound.SND_ASYNC)
        else:
            winsound.MessageBeep(winsound.MB_OK)
        return True
    except Exception as exc:  # noqa: BLE001 - 无音频设备等情况下静默跳过
        LOG.warning("播放提示音失败: %s", exc)
        return False


# --------------------------------------------------------------------------
# 互斥体守卫：临时让微信的单实例检查“看不到”已存在的实例
# --------------------------------------------------------------------------
_DENY_SDDL = "D:(D;;0x1F0001;;;WD)"  # 拒绝 Everyone 对互斥体的全部访问（MUTEX_ALL_ACCESS）


class LaunchGuard:
    """在极短的启动窗口内，将微信单实例互斥体设为拒绝访问，并在结束后还原。

    - 若互斥体此前已存在（微信已在运行）：先保存它的原始 DACL，结束后恢复。
    - 若由本工具新建（微信尚未运行）：拒绝访问会让新实例跳过单实例判断；关闭句柄即销毁。
    不注入、不修改微信文件，也不关闭微信自身的句柄。
    """

    def __init__(self, kind: str):
        if kind not in _MUTEX_BY_KIND:
            raise DuoError("unsupported", "暂不支持该版本的微信客户端。")
        self.name = _MUTEX_BY_KIND[kind]
        self.handle: Optional[int] = None
        self._saved_sd = ctypes.c_void_p()
        self._saved_dacl = ctypes.c_void_p()
        self._restored = False

    def __enter__(self) -> "LaunchGuard":
        self.acquire()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.release()

    def acquire(self) -> None:
        handle = _kernel32.CreateMutexW(None, False, self.name)
        last_error = ctypes.get_last_error()
        if not handle:
            raise DuoError("guard_failed", "无法初始化双开环境，请关闭工具后重试。", f"CreateMutex={ctypes.get_last_error()}")
        self.handle = int(handle)
        existed = last_error == _ERROR_ALREADY_EXISTS

        try:
            if existed:
                rc = _advapi32.GetSecurityInfo(
                    handle, _SE_KERNEL_OBJECT, _DACL_SECURITY_INFORMATION,
                    None, None, ctypes.byref(self._saved_dacl), None, ctypes.byref(self._saved_sd),
                )
                if rc == 0 and self._saved_dacl.value:
                    LOG.info("已保存微信互斥体原始 DACL")
                else:
                    LOG.warning("GetSecurityInfo 未取到原始 DACL (rc=%s)", rc)
                    self._saved_dacl = ctypes.c_void_p()
                    self._saved_sd = ctypes.c_void_p()

            sd = ctypes.c_void_p()
            ok = _advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW(_DENY_SDDL, 1, ctypes.byref(sd), None)
            if not ok or not sd.value:
                raise DuoError("guard_failed", "无法初始化双开环境，请重试。", f"SDDL={ctypes.get_last_error()}")
            try:
                present = wt.BOOL()
                defaulted = wt.BOOL()
                deny_dacl = ctypes.c_void_p()
                _advapi32.GetSecurityDescriptorDacl(sd, ctypes.byref(present), ctypes.byref(deny_dacl), ctypes.byref(defaulted))
                rc = _advapi32.SetSecurityInfo(handle, _SE_KERNEL_OBJECT, _DACL_SECURITY_INFORMATION, None, None, deny_dacl, None)
                if rc != 0:
                    raise DuoError("guard_failed", "无法初始化双开环境，请关闭工具后重试。", f"SetSecurityInfo={rc}")
            finally:
                _kernel32.LocalFree(sd)
            LOG.info("已开启双开守卫（%s，已存在=%s）", self.name, existed)
        except Exception:
            self.release()
            raise

    def release(self) -> None:
        if self.handle is None:
            return
        try:
            if not self._restored:
                if self._saved_dacl.value:
                    rc = _advapi32.SetSecurityInfo(
                        self.handle, _SE_KERNEL_OBJECT, _DACL_SECURITY_INFORMATION, None, None, self._saved_dacl, None
                    )
                    LOG.info("已还原微信互斥体 DACL (rc=%s)", rc)
                self._restored = True
                if self._saved_sd.value:
                    _kernel32.LocalFree(self._saved_sd)
                    self._saved_sd = ctypes.c_void_p()
                    self._saved_dacl = ctypes.c_void_p()
        finally:
            _kernel32.CloseHandle(self.handle)
            self.handle = None
            LOG.info("双开守卫已释放")


# --------------------------------------------------------------------------
# 启动流程
# --------------------------------------------------------------------------
def _bring_to_front(hwnd: int) -> None:
    try:
        SW_RESTORE = 9
        _user32.ShowWindow(hwnd, SW_RESTORE)
        _user32.SetForegroundWindow(hwnd)
    except Exception:  # noqa: BLE001
        pass


def launch_next(
    install: Install,
    on_progress: Optional[Callable[[str], None]] = None,
) -> dict:
    """启动下一个微信实例。成功返回运行信息，失败抛出 DuoError。"""
    if not install.found or not _is_wechat_exe(install.path):
        raise DuoError("not_found", "没有找到可用的微信客户端，请先选择微信程序位置。")

    exe = install.path
    before_windows = _enum_wechat_windows()
    before_pids = {w.pid for w in before_windows}
    if len(before_pids) >= MAX_INSTANCES:
        raise DuoError("limit", "两个微信已经在运行了，无需再开启。", f"count={len(before_pids)}")

    if on_progress:
        on_progress("guard")

    with LaunchGuard(install.kind):
        try:
            proc = subprocess.Popen([exe], cwd=os.path.dirname(exe))
        except OSError as exc:
            LOG.exception("启动微信失败")
            raise DuoError("spawn_failed", "未能启动微信，请确认微信路径有效后再试。", str(exc)) from exc

        LOG.info("已请求启动微信，launcher pid=%s，现有实例=%s", proc.pid, sorted(before_pids))
        if on_progress:
            on_progress("waiting")

        deadline = time.monotonic() + LAUNCH_TIMEOUT
        new_pid: Optional[int] = None
        new_window: Optional[_WindowInfo] = None
        appeared_at: Optional[float] = None

        while time.monotonic() < deadline:
            time.sleep(0.16)
            windows = _enum_wechat_windows()
            current_pids = {w.pid for w in windows}
            fresh = current_pids - before_pids
            if not fresh:
                continue

            # 优先选择出现可见主窗口的新实例
            for pid in sorted(fresh):
                win = _pick_main_window(windows, pid)
                if win and win.visible:
                    new_pid, new_window = pid, win
                    break

            if new_pid is None:
                # 窗口已创建但尚未显示：最多再等 2.2 秒，避免卡在不可见窗口上
                pid = sorted(fresh)[0]
                if appeared_at is None:
                    appeared_at = time.monotonic()
                if time.monotonic() - appeared_at >= 2.2:
                    new_pid = pid
                    new_window = _pick_main_window(windows, pid)
                    break
                continue

            # 新窗口已经可见后，再多给 0.9 秒完成自身初始化，然后才还原守卫
            if new_window is not None and new_window.visible:
                time.sleep(0.9)
                break

        if new_pid is None:
            # 超时前再确认一次：有时窗口出现得比等待循环更晚一点
            late = sorted({w.pid for w in _enum_wechat_windows()} - before_pids)
            if not late:
                LOG.warning("等待新微信实例超时（%.1fs）", LAUNCH_TIMEOUT)
                raise DuoError(
                    "timeout",
                    "微信没有在预期时间内弹出窗口。它可能启动较慢，请稍等片刻；若仍未出现，再点一次重试。",
                )
            new_pid = late[0]
            new_window = _pick_main_window(_enum_wechat_windows(), new_pid)

    # 守卫已释放并还原 DACL
    windows = _enum_wechat_windows()
    pids = sorted({w.pid for w in windows})
    final_window = _pick_main_window(windows, new_pid) or new_window
    if final_window and final_window.visible:
        _bring_to_front(final_window.hwnd)
    LOG.info("新微信实例已就绪 pid=%s，实例数=%s", new_pid, len(pids))
    return {"new_pid": new_pid, "count": len(pids), "pids": pids}


# --------------------------------------------------------------------------
# 引擎：供 UI 调用的门面
# --------------------------------------------------------------------------
class DuoEngine:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._install = Install()
        self._exe_mtime = 0.0
        self._last_launch: Optional[dict] = None
        self.refresh(initial=True)

    # ---- 安装信息 ----
    def refresh(self, initial: bool = False) -> Install:
        with self._lock:
            with _config_lock:
                cfg = _read_config_unlocked()
                custom = str(cfg.get("exe_path") or "").strip()
                # 自定义路径失效时，清掉失效配置，避免一直找不到微信
                if custom and not _is_wechat_exe(custom) and cfg.get("exe_path"):
                    cfg.pop("exe_path", None)
                    _write_config_unlocked(cfg)
            install = discover_install(custom)
            if install.found:
                install.version = _file_version(install.path) or _version_from_dirs(install.path)
                install.custom = bool(install.source == "config")
            self._install = install
            self._exe_mtime = _mtime(install.path) if install.found else 0.0
            if initial:
                LOG.info("安装信息: %s", install)
            return install

    def _current_install(self) -> Install:
        if not self._install.found:
            return self.refresh()
        if not _is_wechat_exe(self._install.path):
            return self.refresh()
        current_mtime = _mtime(self._install.path)
        if current_mtime and current_mtime != self._exe_mtime:
            # 微信自动升级后刷新版本号
            self._exe_mtime = current_mtime
            self._install.version = _file_version(self._install.path) or _version_from_dirs(self._install.path)
        return self._install

    # ---- 状态 ----
    def get_state(self) -> dict:
        with self._lock:
            install = self._current_install()
            pids = instance_pids()
            count = len(pids)
            if not install.found:
                phase = "no_install"
            elif count <= 0:
                phase = "zero"
            elif count == 1:
                phase = "one"
            else:
                phase = "complete"
            return {
                "app": {"name": APP_NAME, "version": APP_VERSION},
                "install": install.to_dict(),
                "count": count,
                "max": MAX_INSTANCES,
                "phase": phase,
                "can_launch": bool(install.found and count < MAX_INSTANCES),
                "options": get_options(),
            }

    # ---- 启动 ----
    def launch(self) -> dict:
        with self._lock:
            install = self._current_install()
            state = self.get_state()
            if state["phase"] == "no_install":
                return {"ok": False, "code": "not_found", "message": "没有找到微信，请先选择微信程序位置。", "state": state}
            if state["count"] >= MAX_INSTANCES:
                return {"ok": False, "code": "limit", "message": "两个微信已经在运行了，无需再开启。", "state": state}
            try:
                result = launch_next(install)
            except DuoError as exc:
                LOG.warning("双开失败 [%s]: %s | %s", exc.code, exc.message, exc.detail)
                return {"ok": False, "code": exc.code, "message": exc.message, "state": self.get_state()}
            except Exception as exc:  # noqa: BLE001
                LOG.exception("双开出现未预期错误")
                return {"ok": False, "code": "unexpected", "message": "启动时遇到一点问题，请重试一次。", "detail": str(exc), "state": self.get_state()}
            self._last_launch = result
            state = self.get_state()
            if state["count"] >= MAX_INSTANCES and state["options"].get("sound_on"):
                play_complete_sound()
            return {"ok": True, "code": "launched", "message": "", "new_pid": result["new_pid"], "state": state}

    # ---- 手动设置路径 ----
    def set_exe_path(self, path: str) -> dict:
        p = os.path.normpath(str(path).strip().strip('"'))
        if not _is_wechat_exe(p):
            return {
                "ok": False,
                "code": "invalid",
                "message": "请选择微信主程序：Weixin.exe（4.x）或 WeChat.exe（3.x）。",
                "state": self.get_state(),
            }
        with self._lock:
            with _config_lock:
                cfg = _read_config_unlocked()
                cfg["exe_path"] = p
                _write_config_unlocked(cfg)
            install = self.refresh()
            if not install.found:
                return {"ok": False, "code": "invalid", "message": "这个位置无法启动微信，请重新选择。", "state": self.get_state()}
            LOG.info("用户指定微信路径: %s", p)
            return {"ok": True, "code": "saved", "message": "", "state": self.get_state()}

    def reset_exe_path(self) -> dict:
        with self._lock:
            with _config_lock:
                cfg = _read_config_unlocked()
                cfg.pop("exe_path", None)
                _write_config_unlocked(cfg)
            self.refresh()
            return {"ok": True, "code": "auto", "message": "", "state": self.get_state()}

    # ---- 设置项 ----
    def options(self) -> dict:
        return get_options()

    def set_option(self, key: str, value) -> dict:
        """修改一个设置开关；仅接受白名单键与布尔值。"""
        with self._lock:
            if key not in SETTING_DEFAULTS or not isinstance(value, bool):
                return {"ok": False, "code": "invalid", "message": "无法识别的设置项。", "options": get_options()}
            if key == "autostart":
                if not set_autostart(value):
                    return {
                        "ok": False,
                        "code": "autostart_failed",
                        "message": "无法写入开机启动项，可能被安全软件拦截了。",
                        "options": get_options(),
                    }
                with _config_lock:
                    cfg = _read_config_unlocked()
                    cfg["autostart"] = value
                    _write_config_unlocked(cfg)
            elif key == "remember_position" and not value:
                with _config_lock:
                    cfg = _read_config_unlocked()
                    cfg["remember_position"] = False
                    cfg.pop("window_x", None)
                    cfg.pop("window_y", None)
                    _write_config_unlocked(cfg)
            else:
                with _config_lock:
                    cfg = _read_config_unlocked()
                    cfg[key] = value
                    _write_config_unlocked(cfg)
            LOG.info("设置已更新: %s=%s", key, value)
            return {"ok": True, "code": "saved", "message": "", "options": get_options()}

    def reset_options(self) -> dict:
        """恢复默认开关（保留手动指定的微信路径）。"""
        with self._lock:
            if not set_autostart(False):
                return {
                    "ok": False,
                    "code": "autostart_failed",
                    "message": "无法关闭开机自启动项，请稍后再试。",
                    "options": get_options(),
                }
            with _config_lock:
                cfg = _read_config_unlocked()
                for key, default in SETTING_DEFAULTS.items():
                    cfg[key] = default
                _write_config_unlocked(cfg)
            LOG.info("设置已恢复默认")
            return {"ok": True, "code": "reset", "message": "", "options": get_options()}

    # ---- 窗口位置记忆 ----
    def remembered_position(self) -> Optional[tuple[int, int]]:
        cfg = load_config()
        if not get_options(cfg).get("remember_position"):
            return None
        x, y = cfg.get("window_x"), cfg.get("window_y")
        if isinstance(x, int) and not isinstance(x, bool) and isinstance(y, int) and not isinstance(y, bool):
            return (x, y)
        return None

    def remember_window_position(self, x: int, y: int) -> None:
        with _config_lock:
            cfg = _read_config_unlocked()
            if not get_options(cfg).get("remember_position"):
                return
            if cfg.get("window_x") == x and cfg.get("window_y") == y:
                return
            cfg["window_x"] = int(x)
            cfg["window_y"] = int(y)
            _write_config_unlocked(cfg)


# --------------------------------------------------------------------------
# 进程内单实例
# --------------------------------------------------------------------------
class AppSingleton:
    """防止工具被重复打开多份；第二份实例会唤起已有窗口后退出。"""

    _MUTEX_NAME = "Local\\WeChatDuo_SingleInstance_v1"

    def __init__(self) -> None:
        self.handle: Optional[int] = None

    def acquire(self) -> bool:
        handle = _kernel32.CreateMutexW(None, False, self._MUTEX_NAME)
        if not handle:
            return True
        self.handle = int(handle)
        return ctypes.get_last_error() != _ERROR_ALREADY_EXISTS

    def release(self) -> None:
        if self.handle:
            _kernel32.CloseHandle(self.handle)
            self.handle = None


def find_app_window(title: str) -> int:
    """定位本工具主窗体的顶层句柄：按 WinForms 窗口类 + 标题精确匹配，避开 WebView2 内部窗。"""
    found: list[int] = []

    def _callback(hwnd, _lparam):
        if not hwnd:
            return True
        cls_buf = ctypes.create_unicode_buffer(128)
        _user32.GetClassNameW(hwnd, cls_buf, 128)
        if "WindowsForms" not in cls_buf.value:
            return True
        length = _user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        title_buf = ctypes.create_unicode_buffer(length + 2)
        _user32.GetWindowTextW(hwnd, title_buf, length + 2)
        if title_buf.value == title:
            found.append(int(hwnd))
            return False
        return True

    try:
        _user32.EnumWindows(_ENUM_WINDOWS_PROC(_callback), 0)
    except Exception:  # noqa: BLE001
        return 0
    return found[0] if found else 0


def show_existing_window(hwnd: int) -> None:
    """把已有主窗体唤到前台：收进托盘（隐藏）或最小化时都能恢复。"""
    try:
        SW_SHOW = 5
        SW_RESTORE = 9
        _user32.IsIconic.argtypes = [ctypes.c_void_p]
        _user32.IsIconic.restype = ctypes.c_int
        if _user32.IsIconic(ctypes.c_void_p(hwnd)):
            _user32.ShowWindow(hwnd, SW_RESTORE)
        else:
            _user32.ShowWindow(hwnd, SW_SHOW)
        _user32.SetForegroundWindow(hwnd)
    except Exception:  # noqa: BLE001
        pass


def focus_existing_window(title: str) -> bool:
    try:
        hwnd = find_app_window(title) or int(_user32.FindWindowW(None, title) or 0)
        if not hwnd:
            return False
        show_existing_window(hwnd)
        return True
    except Exception:  # noqa: BLE001
        return False
