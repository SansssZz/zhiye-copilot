"""Request-local usage and per-session ordering in one application process."""

import contextvars
import threading
from contextlib import contextmanager


class Usage:
    def __init__(self):
        self.current = contextvars.ContextVar("model_usage", default=None)

    def clear(self):
        self.current.set([])

    def append(self, item):
        if self.current.get() is None:
            self.clear()
        self.current.get().append(item)

    def copy(self):
        return list(self.current.get() or [])


class Sessions:
    def __init__(self):
        self.guard = threading.Lock()
        self.live = {}

    @contextmanager
    def hold(self, key):
        # Retain a lock only while there are owners or waiters. Allow nested tool calls.
        with self.guard:
            slot = self.live.setdefault(key, [threading.RLock(), 0])
            slot[1] += 1
        try:
            with slot[0]:
                yield
        finally:
            with self.guard:
                slot[1] -= 1
                if not slot[1]:
                    del self.live[key]
