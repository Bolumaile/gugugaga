"""Dimensionless multipliers on the original throw and slingshot physics."""

# Keep gravity and friction positive. At maximum rebound, the fastest
# component retained at a wall is .82 * 1.15 = .943 of its incoming speed.
RANGES = {
    'strength': (.6, 1.4),
    'gravity': (.7, 1.4),
    'rebound': (.6, 1.15),
    'friction': (.6, 1.6),
}
PRESETS = {
    'gentle': dict(strength=.8, gravity=.9, rebound=.8, friction=1.25),
    'normal': dict.fromkeys(RANGES, 1.),
    'springy': dict(strength=1.2, gravity=.85, rebound=1.1, friction=.8),
}


def normalize_motion(raw):
    """Return an independent snapshot. Invalid fields fall back individually."""
    source = raw if isinstance(raw, dict) else {}
    result = PRESETS['normal'].copy()
    for key, (low, high) in RANGES.items():
        value = source.get(key)
        # Check the bounds before conversion to reject huge ints, NaN and
        # infinities safely. JSON booleans are not numeric multipliers.
        if type(value) in (int, float) and low <= value <= high:
            result[key] = float(value)
    return result
