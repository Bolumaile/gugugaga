"""Plan an unobstructed walk once, then sample it on the animation clock."""
from bisect import bisect_right
from dataclasses import dataclass
from math import dist, sin, tau
import random

from .flight_layout import FlightLayout, FlightScreen
from .sequence_catalog import SPECS
from .window_geometry import clamp_position


# Frames where the feet exchange support, measured on the original clips.
# Initial lift and the final return to standing come from the clip metadata.
CONTACTS = {
    'walk_left': (9, 12, 15, 18, 20, 23),
    'march_in_place': (36, 43, 55, 66, 80, 88, 96, 104, 114, 121, 128),
}
FREE_RADIUS = 180


def _inside(screen, size, point):
    x0, y0, x1, y1 = screen.bounds(size)
    return x0 <= point[0] <= x1 and y0 <= point[1] <= y1


@dataclass(frozen=True)
class Route:
    start: tuple
    target: tuple
    size: tuple
    source: FlightScreen
    destination: FlightScreen
    beats: tuple
    # Across a DPI boundary we interpolate the window centre in physical
    # space, changing coordinate systems once, at the shared screen edge.
    crossing: tuple | None = None

    def position(self, frame):
        if frame <= self.beats[0]:
            return self.start
        if frame >= self.beats[-1]:
            return self.target
        i = bisect_right(self.beats, frame) - 1
        phase = (frame - self.beats[i]) / (self.beats[i+1] - self.beats[i])
        # Slow down a little at each footfall, without freezing between steps.
        t = (i + phase - .35 * sin(tau * phase) / tau) / (len(self.beats) - 1)
        if not self.crossing:
            return tuple(round(a + (b-a)*t) for a,b in zip(self.start, self.target))
        axis, sign, edge = self.crossing
        radius = self.size[axis] / 2
        a = self.source.native(axis, self.start[axis]+radius)
        b = self.destination.native(axis, self.target[axis]+radius)
        centre = a + (b-a)*t
        if (centre-edge)*sign < 0:
            monitor, point = self.source, list(self.start)
        else:
            monitor, point = self.destination, list(self.target)
        point[axis] = round(monitor.logical(axis, centre)-radius)
        return tuple(point)

    def safe_stop(self, position):
        """Do not leave half the window on each screen after interruption."""
        choices = [clamp_position(s.work, self.size, position)
                   for s in (self.source, self.destination)]
        return min(choices, key=lambda point: dist(point, position))


def _crossing(screens, size, start, source, name, beats):
    links = FlightLayout(screens, size).links
    bounds = source.bounds(size)
    directions = [(0,-1)] if name == 'walk_left' else [(0,1),(1,1),(1,-1)]
    for axis, sign in directions:
        if abs(start[axis] - bounds[axis + (2 if sign > 0 else 0)]) > 48:
            continue
        along = 1-axis
        for low, high, src, dst, target_bounds in links.get((bounds,axis,sign), ()):
            if src != source:
                continue
            # Only the native width or height of the left/upper monitor is
            # rounded by Qt. Never use that tolerance to cross a reserved bar.
            before, after = (src, dst) if sign > 0 else (dst, src)
            far = before.geometry[axis] + before.geometry[axis+2]
            if (before.work[axis] + before.work[axis+2] != far or
                    after.work[axis] != after.geometry[axis]):
                continue
            edge = after.geometry[axis]
            if abs(before.native(axis, far)-edge) > before.scale / 2:
                continue
            half = size[along] / 2
            centre = src.native(along, start[along]+half)
            target = list(start)
            target[along] = round(dst.logical(along, centre) - half)
            target[axis] = target_bounds[axis + (2 if sign < 0 else 0)]
            # Both physical footprints must fit throughout the entire seam,
            # including the rounding to integer logical coordinates after it.
            if any(s.native(along, point[along]) < low or
                   s.native(along, point[along]+size[along]) > high
                   for s,point in ((src,start), (dst,target))):
                continue
            if _inside(dst, size, target):
                return Route(start, tuple(target), size, src, dst, beats, (axis, sign, edge))
    return None


def plan_route(mode, screens, size, start, anchor, name, *, rng=random):
    """Use logical top-left coordinates. No reachable destination means stay."""
    if mode not in ('free','explore') or name not in CONTACTS:
        return None
    spec = SPECS.get(name)
    if not spec or not spec.movement:
        return None
    first, stop = spec.movement
    beats = (first, *(i for i in CONTACTS[name] if first < i < stop), stop)
    source = next((s for s in screens if _inside(s, size, start)), None)
    if source is None:
        return None
    if mode == 'explore':
        crossing = _crossing(screens, size, start, source, name, beats)
        if crossing:
            return crossing
    elif (anchor is None or not _inside(source, size, anchor)
          or dist(start, anchor) > FREE_RADIUS):
        return None

    # Local walks follow a single axis. The rectangle and the circular free
    # area are convex, so checking both endpoints also covers every step.
    offsets = [(-112,0), (-84,0), (-56,0)] if name == 'walk_left' else [
        (32,0), (0,32), (0,-32), (-32,0)]
    candidates = []
    for dx,dy in offsets:
        target = clamp_position(source.work, size, (start[0]+dx, start[1]+dy))
        if dist(target,start) < 12:
            continue
        if mode == 'free' and dist(target,anchor) > FREE_RADIUS:
            continue
        candidates.append(target)
    if candidates:
        return Route(start, rng.choice(candidates), size, source, source, beats)
    return None
