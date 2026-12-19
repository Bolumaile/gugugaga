"""Pure selection. Only the host commits an accepted playback."""
import random

from .sequence_catalog import SPECS


def weight(category, preferences, hour, mood, energy):
    value = preferences.get(category, 1.0)
    if category == 'food' and hour in (11, 12, 13, 15, 16):
        value *= 1.6
    if category == 'bedtime' and (hour >= 22 or hour < 5):
        value *= 2
    if category == 'comfort':
        value *= 1 + (100 - mood) / 100
    if category == 'play':
        value *= .5 + energy / 100
    if category == 'focus' and 8 <= hour < 18:
        value *= 1.25
    return value


def choose_action(rows, played, previous, preferences, hour, mood, energy,
                  *, preferred=(), specs=SPECS, rng=random):
    """Prefer the requested action or an unplayed peer, never a disabled row."""
    if not rows:
        return None
    remaining = [row for row in rows if row[0] not in played] or list(rows)
    candidates = [row for row in remaining if row[0] != previous] or remaining
    if preferred:
        exact = [row for row in candidates if row[0] in preferred]
        categories = {specs[name].category for name in preferred if name in specs}
        candidates = exact or [r for r in candidates if specs[r[0]].category in categories]
        if not candidates:
            return None
    weights = [weight(specs[row[0]].category, preferences, hour, mood, energy)
               for row in candidates]
    return rng.choices(candidates, weights=weights, k=1)[0]
