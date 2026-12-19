"""Classify head touches after their rapid-click windows have closed."""
from collections import deque


RAPID_SECONDS = 1.1


class HeadPats:
    def __init__(self):
        self.pending = deque()
        self.streak = deque()

    def advance(self, now, part=None, rapid=False):
        count = 0
        heart = False
        # Each point has its own deadline. A late timer must not turn an
        # older, valid touch into a member of a more recent rapid burst.
        while self.pending and self.pending[0] + RAPID_SECONDS <= now:
            touch = self.pending.popleft()
            count += 1
            while self.streak and touch > self.streak[0] + 10.:
                self.streak.popleft()
            self.streak.append(touch)
            if len(self.streak) == 3:
                heart = True
                self.streak.clear()
        if rapid:
            self.pending.clear()
            self.streak.clear()
            heart = False
        elif part == 'head':
            self.pending.append(now)
        return count, heart

    def remaining(self, now):
        return self.pending[0] + RAPID_SECONDS - now if self.pending else None
