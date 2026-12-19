"""Select at most one local scene per tick, without recording any input content."""
from datetime import datetime, timedelta
import time


DAILY_KINDS = ('morning', 'lunch', 'tea', 'late')
WORK_SECONDS = 50 * 60
ATTENTION_SECONDS = 40 * 60
# Use the existing default drowsiness threshold as a break in active use.
REST_IDLE_SECONDS = 60


def _windows(now):
    """The first meeting wins an overlap. Midnight belongs to the previous night."""
    day = now.date()
    minute = now.hour * 60 + now.minute
    if 5 * 60 <= minute < 12 * 60:
        yield 'morning', day.isoformat()
    if 11 * 60 + 30 <= minute <= 13 * 60 + 30:
        yield 'lunch', day.isoformat()
    if 15 * 60 <= minute <= 17 * 60:
        yield 'tea', day.isoformat()
    if minute >= 23 * 60 or minute < 5 * 60:
        if minute < 5 * 60:
            day -= timedelta(days=1)
        yield 'late', day.isoformat()


class ContextSchedule:
    """Only the host persists a daily key, and only after playback starts."""
    def __init__(self, clock=time.monotonic, local_now=datetime.now):
        self.clock = clock
        self.local_now = local_now
        self._offered = {}
        self._next_id = 0
        self._start(self.clock())

    def _start(self, now):
        self._work = now
        self._untouched = now

    def rest(self):
        """Restart both intervals after an explicit rest."""
        self._start(self.clock())

    def touch(self):
        """A direct interaction resets attention, not the work timer."""
        self._untouched = self.clock()

    def poll(self, idle_seconds, *, enabled, available, seen):
        if not enabled or idle_seconds >= REST_IDLE_SECONDS:
            # A continuing absence can last hours. Do not count it as work.
            self._work = self._untouched = None
            return None
        now = self.clock()
        if self._work is None:
            self._start(now)

        # Consume simultaneous opportunities together. Nothing queues up during
        # focus, full screen, a long interaction or an async load.
        chosen = None
        for kind, key in _windows(self.local_now()):
            if key > self._offered.get(kind, '') and key > seen.get(kind, ''):
                self._offered[kind] = key
                if chosen is None:
                    chosen = kind, key
        if now - self._work >= WORK_SECONDS:
            self._work = float('inf')
            self._next_id += 1
            chosen = chosen or ('work_break', self._next_id)
        if now - self._untouched >= ATTENTION_SECONDS:
            self._untouched = float('inf')
            self._next_id += 1
            chosen = chosen or ('no_interaction', self._next_id)
        return chosen if available else None
