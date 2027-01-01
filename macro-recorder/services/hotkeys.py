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
        self._native_error = None\n        self._poll_thread = None\n        self._poll_stop = None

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

        if os.name == "nt":
            self._poll_stop = Event()
            self._poll_thread = Thread(
                target=self._windows_poll_main,
                args=(actions,),
                daemon=True,
                name="windows-global-hotkey-poll",
            )
            self._poll_thread.start()
            return

        hotkeys = {
            self._spec(record_start): lambda: self.on_action("record_toggle"),
            self._spec(record_stop): lambda: self.on_action("record_stop"),
            self._spec(play_pause): lambda: self.on_action("play_pause"),
            self._spec(stop_playback): lambda: self.on_action("stop_playback"),
        }
        self.listener = keyboard.GlobalHotKeys(hotkeys, suppress=False)
        self.listener.start()

    @staticmethod
    def _parse_windows_key(value: str):
        parts = HotkeyService.normalize(value).split("+")
        modifier_vk = {"ctrl": 0x11, "shift": 0x10, "alt": 0x12, "cmd": 0x5B}
        modifiers = {modifier_vk[p] for p in parts[:-1] if p in modifier_vk}
        key = parts[-1]
        if len(key) == 1 and key.isalnum():
            vk = ord(key.upper())
        elif key.startswith("f") and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
            vk = 0x70 + int(key[1:]) - 1
        else:
            vk = {
                "space": 0x20, "tab": 0x09, "enter": 0x0D, "esc": 0x1B,
                "backspace": 0x08, "delete": 0x2E, "insert": 0x2D,
                "home": 0x24, "end": 0x23, "page_up": 0x21, "page_down": 0x22,
                "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
            }.get(key)
        if vk is None:
            raise ValueError(f"不支持的 Windows 快捷键：{value}")
        return vk, modifiers

    def _windows_poll_main(self, actions):
        import ctypes
        import time

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
        user32.GetAsyncKeyState.restype = ctypes.c_short
        parsed = [(self._parse_windows_key(key), action) for key, action in actions]
        was_down = [False] * len(parsed)

        while not self._poll_stop.is_set():
            for index, ((key_vk, modifiers), action) in enumerate(parsed):
                key_down = bool(user32.GetAsyncKeyState(key_vk) & 0x8000)
                modifiers_down = all(
                    bool(user32.GetAsyncKeyState(vk) & 0x8000)
                    for vk in modifiers
                )
                # 不允许多按未配置的修饰键，避免误触发。
                modifier_vks = (0x11, 0x10, 0x12, 0x5B, 0x5C)
                extra_down = any(
                    bool(user32.GetAsyncKeyState(vk) & 0x8000)
                    for vk in modifier_vks if vk not in modifiers
                )
                down = key_down and modifiers_down and not extra_down
                if down and not was_down[index]:
                    self.on_action(action)
                was_down[index] = down
            self._poll_stop.wait(0.01)

    def ignored_keys(self, *shortcuts: str) -> set[str]:
        """只排除单键控制快捷键，组合键中的修饰键仍允许被录制。"""
        keys = set()
        for shortcut in shortcuts:
            parts = [part for part in self.normalize(shortcut).split("+") if part]
            if len(parts) == 1:
                keys.add(parts[0])
        return keys

    def _spec(self, value: str) -> str:
        return self.to_pynput(value)    def stop(self):
        if self._poll_stop is not None:
            self._poll_stop.set()
        if self._poll_thread is not None:
            self._poll_thread.join(timeout=1.0)
        self._poll_thread = None
        self._poll_stop = None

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
