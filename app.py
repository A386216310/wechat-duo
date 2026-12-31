"""微双开 · 桌面入口（pywebview / WebView2）。"""
from __future__ import annotations

import ctypes
import os
import sys
import threading
import time
from pathlib import Path

import webview

import core

try:
    import tray as tray_mod
except Exception:  # noqa: BLE001 - 托盘模块不可用时退回“关闭即退出”
    tray_mod = None
    core.LOG.exception("系统托盘模块加载失败，关闭按钮将直接退出程序")

APP_TITLE = "微双开"
WINDOW_WIDTH = 980
WINDOW_HEIGHT = 640
WINDOW_BG = "#F2EFE7"


class _RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


class _MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_ulong),
        ("rcMonitor", _RECT),
        ("rcWork", _RECT),
        ("dwFlags", ctypes.c_ulong),
    ]


def _work_areas() -> list[tuple[int, int, int, int]]:
    """所有显示器的可用工作区（已排除任务栏），用于校验上次保存的位置是否还在屏幕内。"""
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        monitor_proc = ctypes.WINFUNCTYPE(
            ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(_RECT), ctypes.c_void_p
        )
        user32.EnumDisplayMonitors.argtypes = [ctypes.c_void_p, ctypes.c_void_p, monitor_proc, ctypes.c_void_p]
        user32.EnumDisplayMonitors.restype = ctypes.c_int
        user32.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        user32.GetMonitorInfoW.restype = ctypes.c_int

        areas: list[tuple[int, int, int, int]] = []

        def _callback(hmon, _hdc, _rect, _data):
            info = _MONITORINFO()
            info.cbSize = ctypes.sizeof(_MONITORINFO)
            if user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
                r = info.rcWork
                areas.append((int(r.left), int(r.top), int(r.right), int(r.bottom)))
            return 1

        user32.EnumDisplayMonitors(None, None, monitor_proc(_callback), None)
        if areas:
            return areas
    except Exception:  # noqa: BLE001
        pass
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        work = _RECT()
        if user32.SystemParametersInfoW(48, 0, ctypes.byref(work), 0):  # SPI_GETWORKAREA
            return [(int(work.left), int(work.top), int(work.right), int(work.bottom))]
    except Exception:  # noqa: BLE001
        pass
    return [(0, 0, 1920, 1040)]


def _position_visible(x: int, y: int, width: int, height: int) -> bool:
    """窗口至少有一块足够大的区域落在某个显示器的工作区内，才认为保存的位置仍可用。"""
    for left, top, right, bottom in _work_areas():
        ix = min(x + width, right) - max(x, left)
        iy = min(y + height, bottom) - max(y, top)
        if ix >= 320 and iy >= 150:
            return True
    return False


def _remembered_or_centered(saved: tuple[int, int] | None, width: int, height: int) -> tuple[int, int, bool]:
    if saved and _position_visible(saved[0], saved[1], width, height):
        return saved[0], saved[1], True
    work = _work_areas()[0]
    left, top, right, bottom = work
    x = left + max(0, (right - left - width) // 2)
    y = top + max(0, (bottom - top - height) // 2)
    return x, y, False


def _watch_window_position(hwnd: int, engine: core.DuoEngine) -> None:
    """拖动窗口后把左上角写回配置；最小化时跳过，窗口销毁后线程自动结束。"""
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.IsWindow.argtypes = [ctypes.c_void_p]
        user32.IsWindow.restype = ctypes.c_int
        user32.IsIconic.argtypes = [ctypes.c_void_p]
        user32.IsIconic.restype = ctypes.c_int
        user32.GetWindowRect.argtypes = [ctypes.c_void_p, ctypes.POINTER(_RECT)]
        user32.GetWindowRect.restype = ctypes.c_int
    except Exception:  # noqa: BLE001
        return

    last: tuple[int, int] | None = None
    while True:
        time.sleep(1.1)
        try:
            if not user32.IsWindow(ctypes.c_void_p(hwnd)):
                break
            if user32.IsIconic(ctypes.c_void_p(hwnd)):
                continue
            if not engine.options().get("remember_position"):
                last = None
                continue
            rect = _RECT()
            if not user32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(rect)):
                break
            if rect.left <= -30000 or rect.top <= -30000:
                continue
            xy = (int(rect.left), int(rect.top))
            if xy != last:
                last = xy
                engine.remember_window_position(*xy)
        except Exception:  # noqa: BLE001
            core.LOG.exception("记录窗口位置失败")
            break


def resource_path(relative: str) -> Path:
    """打包后资源位于 PyInstaller 的 _internal / _MEIPASS 目录。"""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return Path(base) / relative
    return Path(__file__).resolve().parent / relative


def app_icon_path() -> Path | None:
    icon = resource_path(os.path.join("assets", "app.ico"))
    return icon if icon.is_file() else None


class Api:
    """暴露给前端 JS 的接口。pywebview 会把公开方法挂到 window.pywebview.api。"""

    def __init__(self, engine: core.DuoEngine) -> None:
        self._engine = engine
        self._window = None
        self._choosing = False
        self._started_at = time.monotonic()
        self._hwnd = 0
        self._tray = None
        self._tray_lock = threading.RLock()
        self._exiting = False
        self._balloon_shown = False

    def get_state(self) -> dict:
        return self._engine.get_state()

    def launch_next(self) -> dict:
        return self._engine.launch()

    def choose_exe(self) -> dict:
        if self._choosing:
            return {"ok": False, "code": "busy", "message": "选择窗口已经打开了。", "state": self._engine.get_state()}
        if self._window is None:
            return {"ok": False, "code": "no_window", "message": "窗口还没有准备好，请稍后重试。", "state": self._engine.get_state()}
        self._choosing = True
        try:
            current = self._engine.get_state().get("install", {}).get("path") or ""
            directory = os.path.dirname(current) if current and os.path.isdir(os.path.dirname(current)) else ""
            try:
                result = self._window.create_file_dialog(
                    webview.FileDialog.OPEN,
                    directory=directory,
                    allow_multiple=False,
                    file_types=("微信主程序 (*.exe)",),
                )
            except Exception as exc:  # noqa: BLE001
                core.LOG.exception("打开文件选择框失败")
                return {"ok": False, "code": "dialog_failed", "message": "无法打开文件选择窗口，请重试。", "detail": str(exc), "state": self._engine.get_state()}
            if not result:
                return {"ok": False, "code": "cancelled", "state": self._engine.get_state()}
            selected = result[0] if isinstance(result, (list, tuple)) else result
            if not selected:
                return {"ok": False, "code": "cancelled", "state": self._engine.get_state()}
            return self._engine.set_exe_path(str(selected))
        finally:
            self._choosing = False

    def minimize(self) -> bool:
        try:
            if self._window is not None:
                self._window.minimize()
            return True
        except Exception:  # noqa: BLE001
            return False

    def _remember_position(self) -> None:
        hwnd = getattr(self, "_hwnd", 0)
        if not hwnd:
            return
        try:
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            user32.IsIconic.argtypes = [ctypes.c_void_p]
            user32.IsIconic.restype = ctypes.c_int
            user32.GetWindowRect.argtypes = [ctypes.c_void_p, ctypes.POINTER(_RECT)]
            user32.GetWindowRect.restype = ctypes.c_int
            if user32.IsIconic(ctypes.c_void_p(hwnd)):
                return
            rect = _RECT()
            if not user32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(rect)):
                return
            if rect.left <= -30000 or rect.top <= -30000:
                return
            self._engine.remember_window_position(int(rect.left), int(rect.top))
        except Exception:  # noqa: BLE001
            core.LOG.exception("保存窗口位置失败")

    # ---- 系统托盘 ----
    def _tray_wanted(self) -> bool:
        if self._exiting or tray_mod is None:
            return False
        try:
            return bool(self._engine.options().get("close_to_tray"))
        except Exception:  # noqa: BLE001
            return False

    def _ensure_tray(self):
        with self._tray_lock:
            if self._tray is not None:
                return self._tray
            if tray_mod is None:
                return None
            icon = app_icon_path()
            tray = tray_mod.TrayIcon(
                tooltip="微双开 · 点击打开主界面",
                icon_path=str(icon) if icon else "",
                fallback_exe=sys.executable,
                on_show=self._on_tray_show,
                on_exit=self._on_tray_exit,
            )
            if not tray.start():
                core.LOG.warning("创建系统托盘图标失败")
                return None
            self._tray = tray
            core.LOG.info("系统托盘图标已创建")
            return tray

    def _remove_tray(self) -> None:
        with self._tray_lock:
            tray, self._tray = self._tray, None
        if tray is not None:
            try:
                tray.stop()
            except Exception:  # noqa: BLE001
                core.LOG.exception("移除托盘图标失败")
            core.LOG.info("系统托盘图标已移除")

    def _sync_tray(self) -> None:
        """让托盘图标的存废跟随“关闭时收进托盘”开关。"""
        if self._tray_wanted():
            self._ensure_tray()
        else:
            self._remove_tray()

    def _on_tray_show(self) -> None:
        core.LOG.info("从托盘恢复主窗口")
        self._show_main_window()

    def _on_tray_exit(self) -> None:
        core.LOG.info("托盘菜单选择退出")
        self.exit_app()

    def _show_main_window(self) -> None:
        try:
            if self._window is not None:
                self._window.show()
        except Exception:  # noqa: BLE001
            core.LOG.exception("从托盘恢复窗口失败")
        if self._hwnd:
            core.show_existing_window(self._hwnd)

    def exit_app(self) -> None:
        """真正退出程序（关闭窗口、移除托盘）。"""
        with self._tray_lock:
            if self._exiting:
                return
            self._exiting = True
        self._remember_position()
        self._remove_tray()
        try:
            if self._window is not None:
                self._window.destroy()
        except Exception:  # noqa: BLE001
            core.LOG.exception("退出程序失败")

    def hide_to_tray(self) -> bool:
        """把主窗口收进系统托盘；托盘不可用时改为直接退出。返回是否成功隐藏。"""
        if self._exiting:
            return False
        self._remember_position()
        tray = self._ensure_tray()
        if tray is None:
            core.LOG.warning("无法创建托盘图标，关闭时直接退出")
            self.exit_app()
            return False
        try:
            if self._window is not None:
                self._window.hide()
        except Exception:  # noqa: BLE001
            core.LOG.exception("隐藏主窗口失败")
            self.exit_app()
            return False
        core.LOG.info("主窗口已收进系统托盘")
        if not self._balloon_shown:
            self._balloon_shown = True
            tray.notify("微双开仍在后台运行", "点击托盘图标重新打开；右键图标选择「退出微双开」可完全关闭。")
        return True

    def close(self) -> dict:
        """点 × 时调用：按设置收进托盘或直接退出。"""
        if self._exiting:
            return {"ok": True, "action": "exit"}
        self._remember_position()
        if self._tray_wanted():
            if self.hide_to_tray():
                return {"ok": True, "action": "tray"}
            return {"ok": True, "action": "exit"}
        self.exit_app()
        return {"ok": True, "action": "exit"}

    # ---- 设置 ----
    def set_setting(self, key, value) -> dict:
        result = self._engine.set_option(key, value)
        if result.get("ok"):
            if key == "sound_on" and value is True:
                core.play_complete_sound()  # 打开提示音时顺便试听一次
            if key == "close_to_tray":
                self._sync_tray()
        return result

    def reset_settings(self) -> dict:
        result = self._engine.reset_options()
        if result.get("ok"):
            self._sync_tray()
        return result

    def open_data_dir(self) -> dict:
        try:
            core.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
            os.startfile(str(core.CONFIG_DIR))  # noqa: S606 - 打开本工具自己的数据目录
            return {"ok": True, "code": "opened", "message": ""}
        except Exception as exc:  # noqa: BLE001
            core.LOG.exception("打开数据目录失败")
            return {"ok": False, "code": "open_failed", "message": "无法打开数据目录，请稍后重试。", "detail": str(exc)}


def _find_form_hwnd(user32) -> int:
    """按标题与 WinForms 窗口类精确定位主窗体，避开 WebView2 的内部小窗口。"""
    found: list[int] = []
    proc_type = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)
    user32.GetClassNameW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]
    user32.GetWindowTextLengthW.argtypes = [ctypes.c_void_p]
    user32.GetWindowTextW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]
    user32.EnumWindows.argtypes = [proc_type, ctypes.c_void_p]

    def _callback(hwnd, _lparam):
        if not hwnd:
            return 1
        cls = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cls, 256)
        if "WindowsForms" not in cls.value:
            return 1
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return 1
        title = ctypes.create_unicode_buffer(length + 2)
        user32.GetWindowTextW(hwnd, title, length + 2)
        if title.value == APP_TITLE:
            found.append(int(hwnd))
            return 0
        return 1

    user32.EnumWindows(proc_type(_callback), None)
    return found[0] if found else 0


def _polish_native_window(window, engine: core.DuoEngine | None = None) -> int:
    """把客户区精确设为 980×640（逻辑像素），恢复上次位置或居中；Win11 下同时应用系统圆角。"""
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)

        hwnd = 0
        for _ in range(30):
            hwnd = _find_form_hwnd(user32)
            if hwnd:
                break
            time.sleep(0.05)
        if not hwnd:
            core.LOG.warning("未找到主窗体，跳过尺寸校准")
            return 0

        class RECT(ctypes.Structure):
            _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

        GWL_STYLE = -16
        GWL_EXSTYLE = -20
        SWP_NOZORDER = 0x0004
        SWP_NOACTIVATE = 0x0010

        user32.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
        user32.GetWindowLongW.restype = ctypes.c_long
        user32.AdjustWindowRectEx.argtypes = [ctypes.POINTER(RECT), ctypes.c_uint, ctypes.c_int, ctypes.c_uint]
        user32.AdjustWindowRectEx.restype = ctypes.c_int
        user32.GetDpiForWindow.argtypes = [ctypes.c_void_p]
        user32.GetDpiForWindow.restype = ctypes.c_uint

        try:
            dpi = user32.GetDpiForWindow(hwnd) or 96
        except Exception:  # noqa: BLE001
            dpi = 96
        scale = dpi / 96.0
        client_w = int(round(WINDOW_WIDTH * scale))
        client_h = int(round(WINDOW_HEIGHT * scale))

        style = user32.GetWindowLongW(hwnd, GWL_STYLE)
        exstyle = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        frame = RECT(0, 0, 0, 0)
        user32.AdjustWindowRectEx(ctypes.byref(frame), style & 0xFFFFFFFF, 0, exstyle & 0xFFFFFFFF)
        outer_w = client_w + (frame.right - frame.left)
        outer_h = client_h + (frame.bottom - frame.top)

        saved = None
        if engine is not None:
            try:
                saved = engine.remembered_position()
            except Exception:  # noqa: BLE001
                saved = None
        x, y, restored = _remembered_or_centered(saved, outer_w, outer_h)

        user32.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
        user32.SetWindowPos.restype = ctypes.c_int
        user32.SetWindowPos(ctypes.c_void_p(hwnd), None, x, y, outer_w, outer_h, SWP_NOZORDER | SWP_NOACTIVATE)
        core.LOG.info(
            "主窗体已校准: client=%sx%s outer=%sx%s dpi=%s pos=(%s,%s) %s",
            WINDOW_WIDTH, WINDOW_HEIGHT, outer_w, outer_h, dpi, x, y, "恢复上次位置" if restored else "居中",
        )

        # Win11：无边框窗口四角圆角；Win10 静默失败
        try:
            pref = ctypes.c_int(2)
            dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 33, ctypes.byref(pref), ctypes.sizeof(pref))
        except Exception:  # noqa: BLE001
            pass
        return hwnd
    except Exception:  # noqa: BLE001
        core.LOG.exception("调整原生窗口尺寸失败")
        return 0


def _focus_existing() -> bool:
    for _ in range(12):
        if core.focus_existing_window(APP_TITLE):
            return True
        time.sleep(0.15)
    return False


def main() -> int:
    core.setup_logging()
    core.LOG.info("---- 微双开启动 %s ----", core.APP_VERSION)

    # 只允许运行一份工具本身；重复启动时唤起已有窗口。
    singleton = core.AppSingleton()
    if not singleton.acquire():
        _focus_existing()
        return 0

    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("WeChatDuo.Desktop.1")
    except Exception:  # noqa: BLE001
        pass

    try:
        core.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass

    engine = core.DuoEngine()
    api = Api(engine)
    index_file = resource_path(os.path.join("web", "index.html"))
    if not index_file.is_file():
        core.LOG.error("界面资源缺失: %s", index_file)
        return 2

    icon = app_icon_path()
    window = webview.create_window(
        title=APP_TITLE,
        url=index_file.as_uri(),
        js_api=api,
        width=WINDOW_WIDTH,
        height=WINDOW_HEIGHT,
        resizable=False,
        frameless=True,
        easy_drag=False,
        shadow=True,
        hidden=True,
        focus=True,
        background_color=WINDOW_BG,
        text_select=False,
        zoomable=False,
        draggable=False,
        confirm_close=False,
    )
    api._window = window

    storage = core.CONFIG_DIR / "webview"
    try:
        storage.mkdir(parents=True, exist_ok=True)
    except OSError:
        storage = None

    def _on_start() -> None:
        hwnd = _polish_native_window(window, engine)
        api._hwnd = hwnd
        try:
            window.show()
        except Exception:  # noqa: BLE001
            core.LOG.exception("显示窗口失败")
        if hwnd:
            threading.Thread(target=_watch_window_position, args=(hwnd, engine), name="position-watcher", daemon=True).start()
        api._sync_tray()
        core.LOG.info("窗口已就绪，耗时 %.2fs", time.monotonic() - api._started_at)

    def _on_closing():
        # 关闭（含 Alt+F4）前再保存一次窗口位置，避免遗漏最后几秒内的拖动
        api._remember_position()
        if api._exiting:
            return None
        if not api._tray_wanted():
            return None
        # 取消本次关闭，改由托盘接管：稍后隐藏主窗口（避免在 FormClosing 里重入）
        def _defer_hide() -> None:
            time.sleep(0.03)
            api.hide_to_tray()

        threading.Thread(target=_defer_hide, name="hide-to-tray", daemon=True).start()
        return False

    try:
        window.events.closing += _on_closing
    except Exception:  # noqa: BLE001
        core.LOG.warning("绑定关闭事件失败，将仅依靠关闭按钮保存窗口位置")

    # WebView2 仅负责渲染本地界面：关闭后台联网、组件更新、同步与首次运行引导。
    os.environ.setdefault(
        "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS",
        "--disable-background-networking --disable-component-update --disable-sync --no-first-run",
    )

    webview.start(
        func=_on_start,
        gui="edgechromium",
        debug=False,
        private_mode=False,
        storage_path=str(storage) if storage else None,
        icon=str(icon) if icon else None,
    )
    core.LOG.info("---- 微双开退出 ----")
    return 0


if __name__ == "__main__":
    sys.exit(main())
