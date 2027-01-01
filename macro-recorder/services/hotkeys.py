from __future__ import annotations

from pynput import keyboard


class HotkeyService:
    def __init__(self, on_action):
        self.on_action = on_action
        self.listener = None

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
        parts = cls.normalize(value).split("+")
        special = {
            "ctrl", "shift", "alt", "cmd", "enter", "esc", "space", "tab",
            "backspace", "delete", "insert", "home", "end", "page_up", "page_down",
            "up", "down", "left", "right", "caps_lock", "print_screen",
            "num_lock", "scroll_lock", "menu",
        }

        def is_special(part: str) -> bool:
            return part in special or (
                part.startswith("f") and part[1:].isdigit()
                and 1 <= int(part[1:]) <= 24
            )

        if len(parts) == 1:
            return f"<{parts[0]}>" if is_special(parts[0]) else parts[0]
        return "+".join(
            f"<{part}>" if is_special(part) else part for part in parts
        )

    def install(
        self,
        record_start: str,
        record_stop: str,
        record_shared: bool,
        play_pause: str,
        stop_playback: str,
    ):
        self.stop()
        hotkeys = {
            self._spec(record_start): lambda: self.on_action("record_toggle"),
            self._spec(record_stop): lambda: self.on_action("record_stop"),
            self._spec(play_pause): lambda: self.on_action("play_pause"),
            self._spec(stop_playback): lambda: self.on_action("stop_playback"),
        }
        self.listener = keyboard.GlobalHotKeys(hotkeys, suppress=False)
        self.listener.start()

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

    def stop(self):
        listener = self.listener
        self.listener = None
        if listener:
            listener.stop()
            try:
                listener.join(timeout=1.0)
            except RuntimeError:
                pass
