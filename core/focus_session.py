"""One local focus/break session, independent of UI callback frequency."""
import math
import time
import uuid


class FocusSession:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.cancel()

    def cancel(self):
        self.status = 'idle'
        self.session_id = None
        self._settled = False
        self.kind = 'focus'
        self._deadline = 0
        self._paused_remaining = 0
        self._reminder_at = None
        self._duration = 0

    def start(self, kind, seconds):
        if (kind not in ('focus', 'break') or isinstance(seconds, bool)
                or not isinstance(seconds, (int, float)) or not math.isfinite(seconds)
                or not 0 < seconds <= (10800 if kind == 'focus' else 3600)):
            raise ValueError('Invalid focus session duration')
        self.session_id = uuid.uuid4().hex
        self._settled = False
        self.kind = kind
        self._duration = seconds
        self.status = 'running'
        self._deadline = self.clock() + seconds
        self._reminder_at = None

    @property
    def remaining(self):
        if self.status == 'paused':
            return self._paused_remaining
        if self.status == 'running':
            return max(0, self._deadline - self.clock())
        return 0

    @property
    def elapsed(self):
        return max(0, self._duration - self.remaining) if self.status != 'idle' else 0

    def take_settlement(self):
        """Claim actual focus time at completion, cancellation or shutdown."""
        if self.kind != 'focus' or self.session_id is None or self._settled:
            return None
        self._settled = True
        return self.session_id, self.elapsed

    @property
    def quiet(self):
        return self.status == 'running' and self.kind == 'focus' and self.remaining > 0

    def tick(self):
        if self.status == 'running' and self.remaining <= 0:
            self.status = 'complete'
            self._reminder_at = self.clock()

    def pause(self):
        self.tick()
        if self.status == 'running':
            self._paused_remaining = self.remaining
            self.status = 'paused'

    def resume(self):
        if self.status == 'paused':
            self._deadline = self.clock() + self._paused_remaining
            self.status = 'running'

    def snooze(self):
        if self.status == 'complete':
            self._reminder_at = self.clock() + 300

    def take_reminder(self, allowed):
        self.tick()
        if allowed and self._reminder_at is not None and self.clock() >= self._reminder_at:
            self._reminder_at = None
            return self.kind
        return None
