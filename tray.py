"""微双开 · 系统托盘图标（纯 ctypes + Win32，不依赖第三方库）。

托盘图标运行在独立线程的消息循环里：
- 左键单击 / 双击：回调 on_show（恢复主窗口）
- 右键：弹出原生菜单「打开主界面 / 退出微双开」
- notify()：显示一条气泡提示
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import logging
import threading
from typing import Callable, Optional

LOG = logging.getLogger("wechatduo")

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_shell32 = ctypes.WinDLL("shell32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)

# 消息与常量
WM_NULL = 0x0000
WM_CLOSE = 0x0010
WM_DESTROY = 0x0002
WM_COMMAND = 0x0111
WM_TRAYICON = 0x8000 + 1

WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205
WM_CONTEXTMENU = 0x007B
NIN_SELECT = 0x0400
NIN_KEYSELECT = 0x0401

NIM_ADD = 0x00000000
NIM_MODIFY = 0x00000001
NIM_DELETE = 0x00000002

NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004
NIF_INFO = 0x00000010

NIIF_INFO = 0x00000001
NIIF_NOSOUND = 0x00000010

IMAGE_ICON = 1
LR_LOADFROMFILE = 0x00000010
SM_CXSMICON = 49
SM_CYSMICON = 50

MF_STRING = 0x00000000
MF_SEPARATOR = 0x00000800
TPM_RIGHTBUTTON = 0x0002
TPM_RETURNCMD = 0x0100
TPM_NONOTIFY = 0x0080

ID_SHOW = 1
ID_EXIT = 2

_MENU_SHOW = "打开主界面"
_MENU_EXIT = "退出微双开"


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wt.DWORD),
        ("Data2", wt.WORD),
        ("Data3", wt.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class _NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.DWORD),
        ("hWnd", wt.HWND),
        ("uID", wt.UINT),
        ("uFlags", wt.UINT),
        ("uCallbackMessage", wt.UINT),
        ("hIcon", wt.HICON),
        ("szTip", wt.WCHAR * 128),
        ("dwState", wt.DWORD),
        ("dwStateMask", wt.DWORD),
        ("szInfo", wt.WCHAR * 256),
        ("uVersion", wt.UINT),
        ("szInfoTitle", wt.WCHAR * 64),
        ("dwInfoFlags", wt.DWORD),
        ("guidItem", _GUID),
        ("hBalloonIcon", wt.HICON),
    ]


class _WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wt.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wt.HINSTANCE),
        ("hIcon", wt.HICON),
        ("hCursor", wt.HANDLE),
        ("hbrBackground", wt.HBRUSH),
        ("lpszMenuName", wt.LPCWSTR),
        ("lpszClassName", wt.LPCWSTR),
    ]


def _bind() -> None:
    _kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
    _kernel32.GetModuleHandleW.restype = wt.HMODULE

    _user32.RegisterClassW.argtypes = [ctypes.POINTER(_WNDCLASSW)]
    _user32.RegisterClassW.restype = wt.ATOM
    _user32.CreateWindowExW.argtypes = [
        wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID,
    ]
    _user32.CreateWindowExW.restype = wt.HWND
    _user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
    _user32.DefWindowProcW.restype = LRESULT
    _user32.DestroyWindow.argtypes = [wt.HWND]
    _user32.DestroyWindow.restype = wt.BOOL
    _user32.PostQuitMessage.argtypes = [ctypes.c_int]
    _user32.PostQuitMessage.restype = None
    _user32.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]
    _user32.GetMessageW.restype = ctypes.c_int
    _user32.TranslateMessage.argtypes = [ctypes.POINTER(wt.MSG)]
    _user32.TranslateMessage.restype = wt.BOOL
    _user32.DispatchMessageW.argtypes = [ctypes.POINTER(wt.MSG)]
    _user32.DispatchMessageW.restype = LRESULT
    _user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
    _user32.PostMessageW.restype = wt.BOOL
    _user32.LoadImageW.argtypes = [wt.HINSTANCE, wt.LPCWSTR, wt.UINT, ctypes.c_int, ctypes.c_int, wt.UINT]
    _user32.LoadImageW.restype = wt.HANDLE
    _user32.DestroyIcon.argtypes = [wt.HICON]
    _user32.DestroyIcon.restype = wt.BOOL
    _user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    _user32.GetSystemMetrics.restype = ctypes.c_int
    _user32.CreatePopupMenu.argtypes = []
    _user32.CreatePopupMenu.restype = wt.HMENU
    _user32.AppendMenuW.argtypes = [wt.HMENU, wt.UINT, ctypes.c_size_t, wt.LPCWSTR]
    _user32.AppendMenuW.restype = wt.BOOL
    _user32.SetMenuDefaultItem.argtypes = [wt.HMENU, wt.UINT, wt.UINT]
    _user32.SetMenuDefaultItem.restype = wt.BOOL
    _user32.TrackPopupMenu.argtypes = [wt.HMENU, wt.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.HWND, wt.LPVOID]
    _user32.TrackPopupMenu.restype = ctypes.c_int
    _user32.DestroyMenu.argtypes = [wt.HMENU]
    _user32.DestroyMenu.restype = wt.BOOL
    _user32.SetForegroundWindow.argtypes = [wt.HWND]
    _user32.SetForegroundWindow.restype = wt.BOOL
    _user32.GetCursorPos.argtypes = [ctypes.POINTER(wt.POINT)]
    _user32.GetCursorPos.restype = wt.BOOL

    _shell32.Shell_NotifyIconW.argtypes = [wt.DWORD, ctypes.POINTER(_NOTIFYICONDATAW)]
    _shell32.Shell_NotifyIconW.restype = wt.BOOL
    _shell32.ExtractIconW.argtypes = [wt.HINSTANCE, wt.LPCWSTR, wt.UINT]
    _shell32.ExtractIconW.restype = wt.HICON


_bind()


class TrayIcon:
    """一个托盘图标：线程安全的 start / stop / notify。"""

    _CLASS_NAME = "WeChatDuoTrayWnd"
    _WINDOW_TITLE = "WeChatDuoTray"

    def __init__(
        self,
        tooltip: str,
        icon_path: str = "",
        fallback_exe: str = "",
        on_show: Optional[Callable[[], None]] = None,
        on_exit: Optional[Callable[[], None]] = None,
    ) -> None:
        self._tooltip = (tooltip or "微双开")[:127]
        self._icon_path = icon_path or ""
        self._fallback_exe = fallback_exe or ""
        self._on_show = on_show
        self._on_exit = on_exit
        self._ready = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._hwnd: int = 0
        self._hinst = None
        self._icon: int = 0
        self._added = False
        self._nid: Optional[_NOTIFYICONDATAW] = None
        self._wndproc = WNDPROC(self._wndproc_impl)  # 必须保持引用，避免回调被回收
        self._lock = threading.Lock()

    # ---- 对外接口 ----
    @property
    def hwnd(self) -> int:
        return self._hwnd

    def start(self, timeout: float = 3.0) -> bool:
        if self._thread is not None and self._thread.is_alive():
            return bool(self._added)
        self._ready.clear()
        self._thread = threading.Thread(target=self._run, name="tray-icon", daemon=True)
        self._thread.start()
        self._ready.wait(timeout)
        return bool(self._added)

    def stop(self, timeout: float = 2.0) -> None:
        hwnd = self._hwnd
        if hwnd:
            try:
                _user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
            except Exception:  # noqa: BLE001
                pass
        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout)
        self._thread = None

    def notify(self, title: str, message: str) -> bool:
        """弹出一条托盘气泡提示（不发声）。"""
        with self._lock:
            if not self._added or self._nid is None:
                return False
            nid = _NOTIFYICONDATAW()
            ctypes.memmove(ctypes.byref(nid), ctypes.byref(self._nid), ctypes.sizeof(nid))
            nid.uFlags = NIF_INFO
            nid.szInfo = (message or "")[:255]
            nid.szInfoTitle = (title or "")[:63]
            nid.dwInfoFlags = NIIF_INFO | NIIF_NOSOUND
            ok = bool(_shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid)))
            if not ok:
                LOG.warning("托盘气泡提示发送失败: %s", ctypes.get_last_error())
            return ok

    # ---- 内部实现 ----
    def _make_nid(self, flags: int) -> _NOTIFYICONDATAW:
        nid = _NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(_NOTIFYICONDATAW)
        nid.hWnd = self._hwnd
        nid.uID = 1
        nid.uFlags = flags
        nid.hIcon = self._icon or 0
        nid.szTip = self._tooltip
        return nid

    def _load_icon(self) -> int:
        cx = _user32.GetSystemMetrics(SM_CXSMICON) or 16
        cy = _user32.GetSystemMetrics(SM_CYSMICON) or 16
        if self._icon_path:
            handle = _user32.LoadImageW(None, self._icon_path, IMAGE_ICON, cx, cy, LR_LOADFROMFILE)
            if handle:
                return int(handle)
        if self._fallback_exe:
            handle = _shell32.ExtractIconW(None, self._fallback_exe, 0)
            if handle and int(handle) > 1:
                return int(handle)
        return 0

    def _run(self) -> None:
        try:
            hinst = _kernel32.GetModuleHandleW(None)
            wc = _WNDCLASSW()
            wc.lpfnWndProc = self._wndproc
            wc.hInstance = hinst
            wc.lpszClassName = self._CLASS_NAME
            atom = _user32.RegisterClassW(ctypes.byref(wc))
            if not atom:
                err = ctypes.get_last_error()
                if err != 1410:  # ERROR_CLASS_ALREADY_EXISTS：上一次窗口还留着，可直接复用类
                    LOG.warning("注册托盘窗口类失败: %s", err)
                    return
            hwnd = _user32.CreateWindowExW(
                0, self._CLASS_NAME, self._WINDOW_TITLE, 0,
                0, 0, 0, 0, None, None, hinst, None,
            )
            if not hwnd:
                LOG.warning("创建托盘窗口失败: %s", ctypes.get_last_error())
                return
            self._hwnd = int(hwnd)
            self._hinst = hinst
            self._icon = self._load_icon()
            if not self._icon:
                LOG.warning("未能加载托盘图标，托盘仍会创建但没有图标")

            nid = self._make_nid(NIF_MESSAGE | NIF_ICON | NIF_TIP)
            nid.uCallbackMessage = WM_TRAYICON
            added = bool(_shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)))
            if not added:
                LOG.warning("添加托盘图标失败: %s", ctypes.get_last_error())
                _user32.DestroyWindow(hwnd)
                return
            with self._lock:
                self._nid = nid
                self._added = True
            self._ready.set()

            msg = wt.MSG()
            while True:
                ret = _user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret == 0 or ret == -1:
                    break
                _user32.TranslateMessage(ctypes.byref(msg))
                _user32.DispatchMessageW(ctypes.byref(msg))
        except Exception:  # noqa: BLE001
            LOG.exception("托盘线程异常")
        finally:
            self._ready.set()
            self._cleanup()

    def _cleanup(self) -> None:
        with self._lock:
            added = self._added
            self._added = False
        if added:
            nid = _NOTIFYICONDATAW()
            nid.cbSize = ctypes.sizeof(_NOTIFYICONDATAW)
            nid.hWnd = self._hwnd
            nid.uID = 1
            try:
                _shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
            except Exception:  # noqa: BLE001
                pass
        if self._icon:
            try:
                _user32.DestroyIcon(self._icon)
            except Exception:  # noqa: BLE001
                pass
            self._icon = 0
        self._hwnd = 0

    def _dispatch(self, callback: Optional[Callable[[], None]], label: str) -> None:
        if callback is None:
            return

        def _runner() -> None:
            try:
                callback()
            except Exception:  # noqa: BLE001
                LOG.exception("托盘回调失败: %s", label)

        threading.Thread(target=_runner, name=f"tray-{label}", daemon=True).start()

    def _popup_menu(self, hwnd) -> None:
        menu = _user32.CreatePopupMenu()
        if not menu:
            return
        try:
            _user32.AppendMenuW(menu, MF_STRING, ID_SHOW, _MENU_SHOW)
            _user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
            _user32.AppendMenuW(menu, MF_STRING, ID_EXIT, _MENU_EXIT)
            _user32.SetMenuDefaultItem(menu, ID_SHOW, 0)
            pt = wt.POINT()
            _user32.GetCursorPos(ctypes.byref(pt))
            _user32.SetForegroundWindow(hwnd)
            cmd = _user32.TrackPopupMenu(
                menu,
                TPM_RETURNCMD | TPM_RIGHTBUTTON | TPM_NONOTIFY,
                pt.x, pt.y, 0, hwnd, None,
            )
            _user32.PostMessageW(hwnd, WM_NULL, 0, 0)
        finally:
            _user32.DestroyMenu(menu)
        if cmd == ID_SHOW:
            self._dispatch(self._on_show, "show")
        elif cmd == ID_EXIT:
            self._dispatch(self._on_exit, "exit")

    def _wndproc_impl(self, hwnd, msg, wparam, lparam):
        try:
            if msg == WM_TRAYICON:
                event = int(lparam) & 0xFFFF
                if event in (WM_LBUTTONUP, WM_LBUTTONDBLCLK, NIN_SELECT, NIN_KEYSELECT):
                    self._dispatch(self._on_show, "show")
                elif event in (WM_RBUTTONUP, WM_CONTEXTMENU):
                    self._popup_menu(hwnd)
                return 0
            if msg == WM_CLOSE:
                _user32.DestroyWindow(hwnd)
                return 0
            if msg == WM_DESTROY:
                _user32.PostQuitMessage(0)
                return 0
        except Exception:  # noqa: BLE001
            LOG.exception("托盘窗口消息处理失败")
        return _user32.DefWindowProcW(hwnd, msg, wparam, lparam)
