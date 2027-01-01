from __future__ import annotations

from ui.main_window import MainWindow


class EnhancedMainWindow(MainWindow):
    def __init__(self):
        super().__init__()

    def start_recording(self):
        super().start_recording()
        if self._pending and self.record_countdown > 0:
            self._show_countdown()

    def _show_countdown(self):
        self.countdown_overlay.show_countdown(self._countdown_remaining)

    def _countdown_tick(self):
        if not self._pending:
            self._countdown_timer.stop()
            self.countdown_overlay.hide_overlay()
            return
        self._countdown_remaining -= 1
        if self._countdown_remaining <= 0:
            self._countdown_timer.stop()
            self.countdown_overlay.hide_overlay()
            self._begin_recording()
            return
        self.status.setText(f"准备录制：{self._countdown_remaining}")
        self._show_countdown()

    def cancel_record_countdown(self):
        super().cancel_record_countdown()
        self.countdown_overlay.hide_overlay()

    def stop_recording(self):
        super().stop_recording()
        self.countdown_overlay.hide_overlay()

    def stop_all(self):
        super().stop_all()
        self.countdown_overlay.hide_overlay()

    def play(self):
        """播放时保持软件窗口原样，不最小化、不隐藏，直接发送屏幕级键鼠事件。"""
        if self.recorder.recording:
            self.stop_recording()
        if not self.events:
            self.status.setText("没有可播放的操作，请先录制或加载宏。")
            return
        if self.player.running:
            return

        if self.player.play(self.events, self.repeat.value()):
            self.status.setText("播放中：屏幕级键盘/鼠标操作")
            self._refresh()

    def _begin_recording(self):
        self.countdown_overlay.hide_overlay()
        super()._begin_recording()

    def closeEvent(self, event):
        self.countdown_overlay.hide_overlay()
        super().closeEvent(event)
