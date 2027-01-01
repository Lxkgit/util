from __future__ import annotations

import os
import ctypes
from threading import Event, Thread

from pynput import keyboard


class HotkeyService:
    def __init__(self, on_action):
        self.on_action = on_action
        self.listener = None
        self._native_thread = None
        self._native_thread_id = 0
        self._native_ready = Event()
        self._native_error = None

    @staticmethod
    def normalize(value: str) -> str:
        mapping = {
            "escape": "esc", "return": "enter", "control": "ctrl",
            "windows": "cmd", "win": "cmd", "meta": "cmd",
            "pageup": "page_up", "pagedown": "page_down",
            "capslock": "caps_lock",
        }
        parts = []
        for part in value.split("+"):
            part = part.strip().lower()
            if part:
                parts.append(mapping.get(part, part))
        modifier_order = ("ctrl", "shift", "alt", "cmd")
        modifiers = [name for name in modifier_order if name in parts]
        keys = [name for name in parts if name not in modifier_order]
        return "+".join(modifiers + keys)

    @classmethod
    def to_pynput(cls, value: str) -> str:
        normalized = cls.normalize(value)
        parts = normalized.split("+")
        special = {
            "ctrl", "shift", "alt", "cmd", "enter", "esc", "space", "tab",
            "backspace", "delete", "insert", "home", "end", "page_up", "page_down",
            "up", "down", "left", "right", "caps_lock", "print_screen",
            "num_lock", "scroll_lock", "menu",
        }
        def is_special(part: str) -> bool:
            return part in special or (
                part.startswith("f") and part[1:].isdigit() and 1 <= int(part[1:]) <= 24
            )
        if len(parts) == 1:
            return f"<{parts[0]}>" if is_special(parts[0]) else parts[0]
        return "+".join(f"<{part}>" if is_special(part) else part for part in parts)

    @staticmethod
    def _windows_hotkey(value: str):
        parts = HotkeyService.normalize(value).split("+")
        modifiers = 0
        modifier_map = {"alt": 0x0001, "ctrl": 0x0002, "shift": 0x0004, "cmd": 0x0008}
        for part in parts[:-1]:
            if part not in modifier_map:
                raise ValueError(f"不支持的快捷键修饰键：{part}")
            modifiers |= modifier_map[part]
        key = parts[-1]
        if len(key) == 1 and key.isalpha():
            vk = ord(key.upper())
        elif len(key) == 1 and key.isdigit():
            vk = ord(key)
        elif key.startswith("f") and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
            vk = 0x70 + int(key[1:]) - 1
        else:
            vk = {
                "space": 0x20, "tab": 0x09, "enter": 0x0D, "esc": 0x1B,
                "backspace": 0x08, "delete": 0x2E, "insert": 0x2D,
                "home": 0x24, "end": 0x23, "page_up": 0x21, "page_down": 0x22,
                "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
                "print_screen": 0x2C, "caps_lock": 0x14,
            }.get(key)
        if vk is None:
            raise ValueError(f"Windows 原生快捷键暂不支持：{key}")
        return modifiers | 0x4000, vk

    def install(self, record_start: str, record_stop: str, record_shared: bool, play_pause: str, stop_playback: str):
        self.stop()
        actions = [
            (record_start, "record_toggle"),
            (record_stop, "record_stop"),
            (play_pause, "play_pause"),
            (stop_playback, "stop_playback"),
        ]

        # Windows 使用系统级 RegisterHotKey，避免依赖 pynput 的键盘钩子。
        if os.name == "nt":
            try:
                registrations = [(self._windows_hotkey(key), action) for key, action in actions]
                self._native_error = None
                self._native_ready.clear()
                self._native_thread = Thread(
                    target=self._windows_hotkey_main,
                    args=(registrations,),
                    daemon=True,
                    name="windows-global-hotkeys",
                )
                self._native_thread.start()
                if self._native_ready.wait(3.0) and self._native_error is None:
                    return
                self._stop_native()
            except Exception as exc:
                self._native_error = str(exc)

        # 非 Windows 或原生快捷键注册失败时，回退到 pynput。
        hotkeys = {
            self._spec(record_start): lambda: self.on_action("record_toggle"),
            self._spec(record_stop): lambda: self.on_action("record_stop"),
            self._spec(play_pause): lambda: self.on_action("play_pause"),
            self._spec(stop_playback): lambda: self.on_action("stop_playback"),
        }
        self.listener = keyboard.GlobalHotKeys(hotkeys, suppress=False)
        self.listener.start()

    def _windows_hotkey_main(self, registrations):
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        get_thread_id = kernel32.GetCurrentThreadId
        get_thread_id.restype = ctypes.c_uint32
        self._native_thread_id = int(get_thread_id())

        class POINT(ctypes.Structure):
            _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

        class MSG(ctypes.Structure):
            _fields_ = [
                ("hwnd", ctypes.c_void_p), ("message", ctypes.c_uint32),
                ("wParam", ctypes.c_size_t), ("lParam", ctypes.c_ssize_t),
                ("time", ctypes.c_uint32), ("pt", POINT),
            ]

        user32.RegisterHotKey.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_uint, ctypes.c_uint]
        user32.RegisterHotKey.restype = ctypes.c_bool
        user32.UnregisterHotKey.argtypes = [ctypes.c_void_p, ctypes.c_int]
        user32.UnregisterHotKey.restype = ctypes.c_bool
        user32.GetMessageW.argtypes = [ctypes.POINTER(MSG), ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint]
        user32.GetMessageW.restype = ctypes.c_int

        registered = []
        try:
            for hotkey_id, (spec, action) in enumerate(registrations, start=1):
                modifiers, vk = spec
                if not user32.RegisterHotKey(None, hotkey_id, modifiers, vk):
                    raise ctypes.WinError(ctypes.get_last_error())
                registered.append(hotkey_id)
            self._native_ready.set()
            msg = MSG()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == 0x0312:
                    index = int(msg.wParam) - 1
                    if 0 <= index < len(registrations):
                        self.on_action(registrations[index][1])
        except Exception as exc:
            self._native_error = str(exc)
            self._native_ready.set()
        finally:
            for hotkey_id in registered:
                user32.UnregisterHotKey(None, hotkey_id)

    def _stop_native(self):
        thread = self._native_thread
        if thread is None:
            return
        if self._native_thread_id:
            try:
                user32 = ctypes.WinDLL("user32", use_last_error=True)
                user32.PostThreadMessageW(
                    self._native_thread_id, 0x0012, 0, 0
                )
            except Exception:
                pass
        thread.join(timeout=1.5)
        if not thread.is_alive():
            self._native_thread = None
            self._native_thread_id = 0
            self._native_ready.clear()

    def stop(self):
        self._stop_native()
        listener = self.listener
        self.listener = None
        if listener:
            listener.stop()
            try:
                listener.join(timeout=1.0)
            except RuntimeError:
                pass

    def ignored_keys(self, *shortcuts: str) -> set[str]:
        """只排除单键控制快捷键，组合键中的修饰键仍允许被录制。"""
        keys = set()
        for shortcut in shortcuts:
            parts = [part for part in self.normalize(shortcut).split("+") if part]
            if len(parts) == 1:
                keys.add(parts[0])
        return keys

    def _spec(self, value: str) -> str:
        return self.to_pynput(value)
