"""
Windows automation for Gothic 1 Remake: find/focus the game window and play a
key plan with SendInput hardware scan codes (what Unreal Engine 5 reads).

Pure ctypes -- no pywin32 needed. Every Win32 call degrades gracefully: on
non-Windows systems, or when a call fails, functions return False/None and the
caller gets a human-readable reason instead of an exception.
"""

from __future__ import annotations

import os
import sys
import threading
import time
from dataclasses import dataclass
from typing import Callable

from solver import PIN_MINUS, PIN_PLUS, SELECT_NEXT, SELECT_PREV

IS_WINDOWS = sys.platform == "win32"

# --------------------------------------------------------------------------
# Key tables
# --------------------------------------------------------------------------
# Scan code set 1. Keys in EXTENDED need KEYEVENTF_EXTENDEDKEY (0xE0 prefix).
SCAN: dict[str, int] = {
    "a": 0x1E, "b": 0x30, "c": 0x2E, "d": 0x20, "e": 0x12, "f": 0x21,
    "g": 0x22, "h": 0x23, "i": 0x17, "j": 0x24, "k": 0x25, "l": 0x26,
    "m": 0x32, "n": 0x31, "o": 0x18, "p": 0x19, "q": 0x10, "r": 0x13,
    "s": 0x1F, "t": 0x14, "u": 0x16, "v": 0x2F, "w": 0x11, "x": 0x2D,
    "y": 0x15, "z": 0x2C,
    "1": 0x02, "2": 0x03, "3": 0x04, "4": 0x05, "5": 0x06,
    "6": 0x07, "7": 0x08, "8": 0x09, "9": 0x0A, "0": 0x0B,
    "space": 0x39, "enter": 0x1C, "tab": 0x0F, "backspace": 0x0E,
    "lshift": 0x2A, "rshift": 0x36, "lctrl": 0x1D, "lalt": 0x38,
    "up": 0x48, "down": 0x50, "left": 0x4B, "right": 0x4D,
    "home": 0x47, "end": 0x4F, "pageup": 0x49, "pagedown": 0x51,
    "insert": 0x52, "delete": 0x53,
    "num8": 0x48, "num2": 0x50, "num4": 0x4B, "num6": 0x4D,
    "f1": 0x3B, "f2": 0x3C, "f3": 0x3D, "f4": 0x3E, "f5": 0x3F, "f6": 0x40,
    "f7": 0x41, "f8": 0x42, "f9": 0x43, "f10": 0x44, "f11": 0x57, "f12": 0x58,
}
EXTENDED = {"up", "down", "left", "right", "home", "end", "pageup", "pagedown",
            "insert", "delete"}

# Virtual-key codes for the abort hotkey (polled with GetAsyncKeyState).
ABORT_VK: dict[str, int] = {
    "esc": 0x1B, "f8": 0x77, "f9": 0x78, "f10": 0x79, "f11": 0x7A, "f12": 0x7B,
    "pause": 0x13, "end": 0x23, "delete": 0x2E, "backspace": 0x08,
}

# Executables that may have "Gothic" in a window title but are never the game.
NOT_GAME_EXES = {
    "chrome.exe", "msedge.exe", "firefox.exe", "opera.exe", "brave.exe",
    "vivaldi.exe", "explorer.exe", "discord.exe", "steam.exe", "steamwebhelper.exe",
    "code.exe", "cursor.exe", "notepad.exe", "notepad++.exe", "obs64.exe",
    "python.exe", "pythonw.exe", "epicgameslauncher.exe", "galaxyclient.exe",
}


def normalize_key(name: str) -> str:
    return (name or "").strip().lower().replace(" ", "")


def is_valid_key(name: str) -> bool:
    return normalize_key(name) in SCAN


# --------------------------------------------------------------------------
# Win32 bindings
# --------------------------------------------------------------------------
if IS_WINDOWS:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)

    ULONG_PTR = ctypes.c_size_t

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG),
                    ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                    ("dwExtraInfo", ULONG_PTR)]

    class HARDWAREINPUT(ctypes.Structure):
        _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD),
                    ("wParamH", wintypes.WORD)]

    class _INPUTUNION(ctypes.Union):
        _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]

    class INPUT(ctypes.Structure):
        _anonymous_ = ("u",)
        _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]

    INPUT_KEYBOARD = 1
    KEYEVENTF_EXTENDEDKEY = 0x0001
    KEYEVENTF_KEYUP = 0x0002
    KEYEVENTF_SCANCODE = 0x0008
    SW_RESTORE = 9
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    TOKEN_QUERY = 0x0008
    TokenElevation = 20
    VK_MENU = 0x12

    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
    user32.SendInput.restype = wintypes.UINT
    user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindow.argtypes = [wintypes.HWND]
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.BringWindowToTop.argtypes = [wintypes.HWND]
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    user32.GetAsyncKeyState.restype = ctypes.c_short
    user32.keybd_event.argtypes = [wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ULONG_PTR]
    kernel32.GetCurrentThreadId.restype = wintypes.DWORD
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD,
                                          ctypes.POINTER(wintypes.HANDLE)]
    advapi32.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p,
                                             wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]


# --------------------------------------------------------------------------
# Window discovery & focus
# --------------------------------------------------------------------------
@dataclass
class GameWindow:
    hwnd: int
    title: str
    pid: int
    exe: str


def _window_title(hwnd) -> str:
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value


def _process_exe(pid: int) -> str:
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(1024)
        buf = ctypes.create_unicode_buffer(size.value)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return os.path.basename(buf.value).lower()
        return ""
    finally:
        kernel32.CloseHandle(handle)


def find_game_window(keywords: list[str]) -> GameWindow | None:
    """Best visible top-level window whose title contains one of `keywords`.

    Earlier keywords are treated as more specific. Our own windows, browsers,
    launchers and editors are ignored so a "Gothic" YouTube tab never wins.
    """
    if not IS_WINDOWS:
        return None
    needles = [k.strip().lower() for k in keywords if k and k.strip()]
    if not needles:
        return None
    own_pid = os.getpid()
    candidates: list[tuple[int, GameWindow]] = []

    def callback(hwnd, _lparam):
        try:
            if not user32.IsWindowVisible(hwnd):
                return True
            title = _window_title(hwnd)
            if not title:
                return True
            low = title.lower()
            idx = next((i for i, k in enumerate(needles) if k in low), None)
            if idx is None:
                return True
            pid = wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == own_pid:
                return True
            exe = _process_exe(pid.value)
            if exe in NOT_GAME_EXES:
                return True
            score = (len(needles) - idx) * 10
            if "gothic" in exe:
                score += 50
            if exe.endswith("-shipping.exe"):
                score += 20
            candidates.append((score, GameWindow(int(hwnd), title, pid.value, exe)))
        except Exception:
            pass
        return True

    try:
        user32.EnumWindows(WNDENUMPROC(callback), 0)
    except OSError:
        return None
    if not candidates:
        return None
    candidates.sort(key=lambda c: c[0], reverse=True)
    return candidates[0][1]


def is_window_alive(hwnd: int) -> bool:
    return bool(IS_WINDOWS and hwnd and user32.IsWindow(hwnd))


def foreground_hwnd() -> int:
    if not IS_WINDOWS:
        return 0
    return int(user32.GetForegroundWindow() or 0)


def focus_window(hwnd: int, attempts: int = 6) -> bool:
    """Bring `hwnd` to the foreground and verify it. Returns True on success.

    Windows only lets the foreground process hand focus away, so we combine the
    usual workarounds: restore if minimised, attach to the foreground thread's
    input queue, and (if that is still refused) tap ALT, which unlocks
    SetForegroundWindow for the calling process.
    """
    if not is_window_alive(hwnd):
        return False
    try:
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, SW_RESTORE)
            time.sleep(0.15)
        for attempt in range(attempts):
            if foreground_hwnd() == hwnd:
                return True
            fg = user32.GetForegroundWindow()
            fg_thread = user32.GetWindowThreadProcessId(fg, None) if fg else 0
            cur_thread = kernel32.GetCurrentThreadId()
            attached = False
            if fg_thread and fg_thread != cur_thread:
                attached = bool(user32.AttachThreadInput(cur_thread, fg_thread, True))
            try:
                if attempt >= 1:
                    user32.keybd_event(VK_MENU, 0, 0, 0)
                    user32.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0)
                user32.BringWindowToTop(hwnd)
                user32.SetForegroundWindow(hwnd)
            finally:
                if attached:
                    user32.AttachThreadInput(cur_thread, fg_thread, False)
            time.sleep(0.12)
        return foreground_hwnd() == hwnd
    except OSError:
        return False


# --------------------------------------------------------------------------
# Privilege checks (UIPI blocks input from a normal process into an admin one)
# --------------------------------------------------------------------------
def is_current_process_elevated() -> bool:
    if not IS_WINDOWS:
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def is_process_elevated(pid: int) -> bool | None:
    """True/False, or None when we are not even allowed to ask (likely elevated)."""
    if not IS_WINDOWS:
        return None
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return None
    token = wintypes.HANDLE()
    try:
        if not advapi32.OpenProcessToken(handle, TOKEN_QUERY, ctypes.byref(token)):
            return None
        elevation = wintypes.DWORD(0)
        size = wintypes.DWORD(0)
        ok = advapi32.GetTokenInformation(token, TokenElevation, ctypes.byref(elevation),
                                          ctypes.sizeof(elevation), ctypes.byref(size))
        return bool(elevation.value) if ok else None
    finally:
        if token:
            kernel32.CloseHandle(token)
        kernel32.CloseHandle(handle)


def privilege_warning(win: GameWindow | None) -> str | None:
    if not IS_WINDOWS or win is None or is_current_process_elevated():
        return None
    if is_process_elevated(win.pid):
        return ("The game runs as Administrator but this helper does not. Windows (UIPI) "
                "silently drops simulated keys sent to elevated programs.\n\n"
                "Restart this helper as Administrator (or run the game normally).")
    return None


# --------------------------------------------------------------------------
# Key sending
# --------------------------------------------------------------------------
class InputBlockedError(RuntimeError):
    pass


def _send_scan(key: str, key_up: bool) -> None:
    flags = KEYEVENTF_SCANCODE
    if key_up:
        flags |= KEYEVENTF_KEYUP
    if key in EXTENDED:
        flags |= KEYEVENTF_EXTENDEDKEY
    inp = INPUT(type=INPUT_KEYBOARD)
    inp.ki = KEYBDINPUT(0, SCAN[key], flags, 0, 0)
    sent = user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
    if sent != 1:
        err = ctypes.get_last_error()
        raise InputBlockedError(
            f"SendInput was rejected by Windows (error {err}). This usually means the game "
            "runs as Administrator, or a secure desktop (UAC prompt / lock screen) is active.")


def abort_pressed(abort_key: str) -> bool:
    if not IS_WINDOWS:
        return False
    vk = ABORT_VK.get(normalize_key(abort_key))
    return bool(vk and user32.GetAsyncKeyState(vk) & 0x8000)


# --------------------------------------------------------------------------
# Plans
# --------------------------------------------------------------------------
@dataclass
class KeySettings:
    """Game keys. Up/Down move the selection to the gate above/below (Gate 1 is the bottom
    plate, so Up = next gate number); Left/Right slide the selected gate."""
    up: str = "w"
    down: str = "s"
    left: str = "a"
    right: str = "d"
    reset: str = "r"
    use_reset: bool = True
    invert_slide: bool = True


def action_label(action: int, keys: KeySettings) -> str:
    """Human name of the key behind a solver action: Up, Down, Left or Right."""
    if action == SELECT_NEXT:
        return "Up"
    if action == SELECT_PREV:
        return "Down"
    pin_minus_is_right = keys.invert_slide
    if action == PIN_MINUS:
        return "Right" if pin_minus_is_right else "Left"
    return "Left" if pin_minus_is_right else "Right"


def key_for_label(label: str, keys: KeySettings) -> str:
    return normalize_key({"Up": keys.up, "Down": keys.down, "Left": keys.left,
                          "Right": keys.right, "Reset": keys.reset}[label])


def build_key_plan(actions: list[int], keys: KeySettings) -> list[str]:
    """Translate solver actions into key names (reset is handled by the player)."""
    return [key_for_label(action_label(a, keys), keys) for a in actions]


@dataclass
class KeyRun:
    label: str     # Reset / Up / Down / Left / Right
    key: str       # the physical key, e.g. "w"
    count: int


def build_key_runs(actions: list[int], keys: KeySettings) -> list[KeyRun]:
    """The key presses as shown to the user: optional Reset first, then runs like Up x2, Left x3.
    This is exactly the sequence Execute sends (same order, same keys)."""
    runs: list[KeyRun] = []
    if keys.use_reset:
        runs.append(KeyRun("Reset", normalize_key(keys.reset), 1))
    for a in actions:
        label = action_label(a, keys)
        if runs and runs[-1].label == label and label != "Reset":
            runs[-1].count += 1
        else:
            runs.append(KeyRun(label, key_for_label(label, keys), 1))
    return runs


def format_key_runs(runs: list[KeyRun], with_keys: bool = False) -> str:
    parts = []
    for r in runs:
        text = r.label if r.count == 1 else f"{r.label} ×{r.count}"
        if with_keys:
            text += f" [{r.key.upper()}]"
        parts.append(text)
    return ", ".join(parts)


@dataclass
class PlaybackConfig:
    focus_delay_ms: int = 300
    key_hold_ms: int = 40
    between_keys_ms: int = 10
    reset_key: str = "r"
    use_reset: bool = True
    reset_delay_ms: int = 1000
    abort_key: str = "esc"
    countdown_s: int = 5            # used only when the window cannot be focused


class PlaybackAborted(Exception):
    pass


class KeyPlayer:
    """Plays a key plan on a worker thread. Callbacks run on that thread."""

    def __init__(self, keys: list[str], cfg: PlaybackConfig, window: GameWindow | None,
                 on_status: Callable[[str], None], on_progress: Callable[[int, int], None],
                 on_done: Callable[[bool, str], None]):
        self.keys = [normalize_key(k) for k in keys]
        self.cfg = cfg
        self.window = window
        self.on_status = on_status
        self.on_progress = on_progress
        self.on_done = on_done
        self._stop = threading.Event()
        self._held: str | None = None
        self.thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self.thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _check_abort(self) -> None:
        if self._stop.is_set() or abort_pressed(self.cfg.abort_key):
            raise PlaybackAborted("Aborted.")

    def _sleep(self, ms: float) -> None:
        end = time.perf_counter() + ms / 1000.0
        while True:
            self._check_abort()
            left = end - time.perf_counter()
            if left <= 0:
                return
            time.sleep(min(0.01, left))

    def _verify_focus(self) -> None:
        if self.window is None:
            return
        if not is_window_alive(self.window.hwnd):
            raise PlaybackAborted("The game window closed.")
        if foreground_hwnd() != self.window.hwnd:
            raise PlaybackAborted("Game lost focus (alt-tab / popup) -- playback stopped for safety.")

    def _press(self, key: str) -> None:
        self._held = key
        _send_scan(key, False)
        try:
            self._sleep(self.cfg.key_hold_ms)
        finally:
            _send_scan(key, True)
            self._held = None

    def _acquire_focus(self) -> None:
        if self.window is not None:
            self.on_status(f"Focusing '{self.window.title}'...")
            if focus_window(self.window.hwnd):
                return
            self.on_status("Windows refused the focus change -- click the game window now "
                           f"({self.cfg.countdown_s}s)...")
            end = time.perf_counter() + self.cfg.countdown_s
            while time.perf_counter() < end:
                self._check_abort()
                if foreground_hwnd() == self.window.hwnd:
                    return
                time.sleep(0.05)
            raise PlaybackAborted("Could not bring the game to the front.")
        for s in range(self.cfg.countdown_s, 0, -1):
            self.on_status(f"Game window not detected -- switch to the game. Starting in {s}s...")
            self._sleep(1000)

    def _run(self) -> None:
        if not IS_WINDOWS:
            self.on_done(False, "Key playback only works on Windows.")
            return
        total = len(self.keys)
        try:
            bad = [k for k in self.keys if k not in SCAN]
            if self.cfg.use_reset and normalize_key(self.cfg.reset_key) not in SCAN:
                bad.append(self.cfg.reset_key)
            if bad:
                raise PlaybackAborted(f"Unknown key(s) in plan: {', '.join(sorted(set(bad)))}")

            self._acquire_focus()
            self._sleep(self.cfg.focus_delay_ms)
            self._verify_focus()

            if self.cfg.use_reset:
                self.on_status("Resetting lock...")
                self._press(normalize_key(self.cfg.reset_key))
                self._sleep(self.cfg.reset_delay_ms)

            self.on_status(f"Playing {total} keys -- hold {self.cfg.abort_key.upper()} to abort.")
            for i, key in enumerate(self.keys, 1):
                self._verify_focus()
                self._press(key)
                self.on_progress(i, total)
                if i < total:
                    self._sleep(self.cfg.between_keys_ms)
            self.on_done(True, f"Done -- {total} keys sent.")
        except PlaybackAborted as e:
            self.on_done(False, str(e))
        except InputBlockedError as e:
            self.on_done(False, str(e))
        except Exception as e:  # never let the worker die silently
            self.on_done(False, f"Unexpected error: {e}")
        finally:
            if self._held:
                try:
                    _send_scan(self._held, True)
                except Exception:
                    pass
