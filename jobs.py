# SPDX-License-Identifier: GPL-3.0-only
"""Background tasks shared by the main window and photo editors."""

from collections import deque
from threading import Condition, Event

from PySide6.QtCore import QThread, Signal


class Cancelled(Exception):
    pass


class Job(QThread):
    progress = Signal(int, int, str)

    def __init__(self, action, parent):
        super().__init__(parent)
        self.action = action
        self.cancelled = Event()
        self.result = None
        self.error = None

    def check(self):
        if self.cancelled.is_set():
            raise Cancelled()

    def run(self):
        try:
            self.result = self.action(self.progress.emit, self.check)
        except Exception as error:
            self.error = error


class PreviewWorker(QThread):
    """Render the most recent request and prepare nearby photos during idle time."""

    rendered = Signal(object, object)
    failed = Signal(object, str)

    def __init__(self, parent):
        super().__init__(parent)
        self.condition = Condition()
        self.pending = None
        self.stopping = False

    def request(self, renderer, seconds):
        with self.condition:
            self.pending = renderer, seconds
            self.condition.notify()

    def shutdown(self):
        with self.condition:
            self.stopping = True
            self.condition.notify()
        self.wait()

    def run(self):
        renderer = None
        warm = deque()
        cached_area = ()
        while True:
            with self.condition:
                self.condition.wait_for(lambda: self.stopping or self.pending is not None or warm)
                if self.stopping:
                    return
                request, self.pending = self.pending, None
            if request is None:
                try:
                    renderer.image(warm.popleft())
                except Exception:
                    # Report an unreadable photo when it is actually requested for the preview.
                    pass
                continue

            requested, seconds = request
            if requested is not renderer:
                renderer = requested
                warm.clear()
                cached_area = ()
            if renderer is not None:
                clip, _ = renderer.timeline.at(seconds)
                key = clip.first or clip.second
                if key not in cached_area:
                    keys = renderer.timeline.keys
                    active = keys.index(key)
                    count = renderer.cache_size
                    start = max(0, min(active - count // 2, len(keys) - count))
                    cached_area = keys[start:start + count]
                    warm = deque(cached_area)
                try:
                    frame = renderer.frame(seconds)
                except Exception as error:
                    self.failed.emit(renderer, str(error))
                else:
                    self.rendered.emit(renderer, frame)
