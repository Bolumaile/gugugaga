"""Map a flying window across shared display edges without depending on Qt."""
from dataclasses import dataclass


@dataclass(frozen=True)
class FlightScreen:
    # Qt on Windows keeps native screen origins but scales distances from them.
    geometry: tuple  # x, y, width, height
    work: tuple
    scale: float = 1.

    def native(self, axis, coordinate):
        origin = self.geometry[axis]
        return origin + (coordinate - origin) * self.scale

    def logical(self, axis, coordinate):
        origin = self.geometry[axis]
        return origin + (coordinate - origin) / self.scale

    def bounds(self, size):
        x, y, w, h = self.work
        return (x, y, x + w - size[0], y + h - size[1])


class FlightLayout:
    """Snapshot the monitors at release. Only shared sections are passable."""
    def __init__(self, screens, size):
        self.half = (size[0]/2, size[1]/2)
        self.links = {}
        usable = [s for s in screens if s.work[2] >= size[0] and s.work[3] >= size[1]]
        for a in usable:
            for b in usable:
                if a is b:
                    continue
                for axis in (0, 1):
                    # Match actual monitor edges, not the smaller work areas.
                    # Rounding a logical screen dimension can cost a native pixel.
                    edge = a.geometry[axis] + a.geometry[axis+2] * a.scale
                    if abs(edge - b.geometry[axis]) > 1.5:
                        continue
                    other = 1 - axis
                    low = max(s.native(other, s.work[other]) for s in (a,b))
                    high = min(s.native(other, s.work[other]+s.work[other+2]) for s in (a,b))
                    if high - low <= 1.5:  # a corner, not a shared side
                        continue
                    for src, dst, sign in ((a,b,1), (b,a,-1)):
                        key = (src.bounds(size), axis, sign)
                        self.links.setdefault(key, []).append((low, high, src, dst, dst.bounds(size)))

    def passage(self, bounds, position, axis, sign):
        """Return the receiving bounds, position and scale, or None at a wall.

        Allow the window to straddle an open edge. Switch coordinate systems
        only when the centre crosses, keeping the distance travelled past it.
        """
        other = 1 - axis
        for low, high, src, dst, target in self.links.get((bounds, axis, sign), ()):
            along = src.native(other, position[other] + self.half[other])
            if not low <= along < high:
                continue
            edge = src.work[axis] + (src.work[axis+2] if sign > 0 else 0)
            over = position[axis] + self.half[axis] - edge
            if over * sign <= 0:
                return bounds, position, 1.
            ratio = src.scale / dst.scale
            entry = dst.work[axis] + (dst.work[axis+2] if sign < 0 else 0)
            result = [0., 0.]
            result[axis] = entry + over * ratio - self.half[axis]
            result[other] = dst.logical(other, along) - self.half[other]
            return target, result, ratio
        return None
