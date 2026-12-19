"""Choose at most one response per actual throw, independent of playback."""
from collections import deque
import random


class ImpactPolicy:
    def __init__(self, rng=None):
        self._rng = random if rng is None else rng
        self._last_id = -1
        self._recent = deque(maxlen=3)
        self._soothe_until = None
        self._next_proud = 0.

    def settle(self, flight, now, caught=False):
        """Use monotonic time. A catch consumes the flight even if grabbed again."""
        if flight is None or flight.flight_id <= self._last_id:
            return None
        self._last_id = flight.flight_id
        self._recent.append(now)
        self.cancel()
        if caught:
            return 'caught'

        # A pat can change the outcome of this reaction even if anger won.
        if flight.collisions >= 2 or flight.heavy:
            self._soothe_until = now + 8.
        if len(self._recent) == 3 and now - self._recent[0] <= 30.:
            return 'angry'
        if flight.collisions >= 2:
            return 'dizzy'
        if flight.heavy:
            return 'bump'
        if flight.crossings and flight.end_bounds != flight.start_bounds:
            return 'arrival'
        if (not flight.collisions and not flight.crossings and not flight.touched_edge
                and now >= self._next_proud and self._rng.random() < .10):
            self._next_proud = now + 120.
            return 'proud'
        return None

    def soothe(self, now):
        """Consume the one-shot branch. The caller filters out rapid pokes."""
        deadline = self._soothe_until
        self.cancel()
        return deadline is not None and now <= deadline

    def cancel(self):
        """A new drag invalidates the pat branch, but not the throw history."""
        self._soothe_until = None
