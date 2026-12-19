"""Local, rate-limited greetings; no activity contents or history are collected."""
import time
from collections import deque


class SceneQueue:
    """Keep only the highest priority opportunity, never a backlog."""
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.seen = deque(maxlen=256)
        self.clear()

    def clear(self):
        self.kind = None
        self.identifier = None
        self.priority = 0
        self.expires = 0

    def current(self):
        if self.kind and self.clock() >= self.expires:
            self.clear()
        return self.kind

    def offer(self, kind, identifier, priority, ttl):
        key = kind, identifier
        if key in self.seen:
            return False
        self.seen.append(key)
        if self.current() and priority <= self.priority:
            return False
        self.kind, self.priority, self.identifier = kind, priority, identifier
        self.expires = self.clock() + ttl
        return True


class ContextCompanion:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self._away = False
        self._pending_until = None
        self._last_message = float('-inf')

    def mark_message(self):
        self._last_message = self.clock()
        self._pending_until = None

    def observe(self, idle_seconds, *, enabled, allowed):
        now = self.clock()
        if not enabled:
            self._away = False
            self._pending_until = None
            return None
        if idle_seconds >= 600:
            self._away = True
        elif self._away and 0 <= idle_seconds < 3:
            self._away = False
            self._pending_until = now + 30
        if self._pending_until is None:
            return None
        if now >= self._pending_until:
            self._pending_until = None
        elif allowed and now - self._last_message >= 300:
            self.mark_message()
            return '回来啦！慢慢来，我陪着你。'
        return None

    @staticmethod
    def greeting(hour):
        if 5 <= hour < 12:
            return '早上好，今天也一起慢慢来。'
        if 12 <= hour < 18:
            return '下午好，我来陪你啦。'
        if 18 <= hour < 23:
            return '晚上好，忙完也记得歇一歇。'
        return '夜深啦，我轻轻陪着你，也记得照顾自己。'
