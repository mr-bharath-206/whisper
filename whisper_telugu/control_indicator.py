import os
import subprocess
import sys

from .indicator import DEFAULT_TEXT
from .physical import EscapeWatcher


class ControlIndicator:
    def __init__(self, text: str = DEFAULT_TEXT):
        self.text = text
        self.process = None
        self.watcher = EscapeWatcher()

    def start(self):
        if os.name == "nt" and self.process is None:
            self.watcher.start()
            self.process = subprocess.Popen(
                [sys.executable, "-m", "whisper_telugu.indicator", str(os.getpid()), "--text", self.text],
                creationflags=subprocess.CREATE_NO_WINDOW)

    def close(self):
        self.watcher.stop()
        if self.process:
            try:
                self.process.terminate()
                self.process.wait(timeout=5)
            except Exception:
                try:
                    self.process.kill()
                except Exception:
                    pass
            finally:
                self.process = None
