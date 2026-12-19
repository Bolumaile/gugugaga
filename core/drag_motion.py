"""Spring dragging, sliding and throws in logical desktop pixels."""
import math
from collections import deque
from dataclasses import dataclass
from itertools import count

from core.motion_preferences import normalize_motion


# A deliberate flick must cover some distance as well as being fast. This
# keeps a short twitch or a normal repositioning gesture out of ballistic mode.
FLICK_SPEED = 1150.0
MIN_TRAVEL = 24.0
MIN_SPAN = .008
SLING_MAX_PULL = 180.0
SLING_MAX_SPEED = 2700.0
MIN_IMPACT = .75
HEAVY_IMPACT = 1.8
_flight_ids = count(1)


@dataclass(frozen=True)
class Impact:
    bounds: tuple
    edge: str
    speed: float  # absolute normal velocity before restitution, in logical px/s
    strength: float  # available work-area spans per second


class FlightStats:
    """Observations for one real throw, kept until the next grab or cancel."""
    def __init__(self, start_bounds):
        self.flight_id = next(_flight_ids)
        self.route = [start_bounds]
        self.impacts = []
        self.touched_edge = False
        self.strongest = 0.

    @property
    def start_bounds(self):
        return self.route[0]

    @property
    def end_bounds(self):
        return self.route[-1]

    @property
    def crossings(self):
        return len(self.route) - 1

    @property
    def collisions(self):
        return len(self.impacts)

    @property
    def heavy(self):
        return self.strongest >= HEAVY_IMPACT

    def contact(self, bounds, axis, speed, gravity):
        # Even a graze disqualifies a clean landing without becoming a hit.
        if axis == 0 or speed < 0:
            self.touched_edge = True
        span = bounds[axis+2] - bounds[axis]
        if span <= 0:
            return
        strength = abs(speed) / span
        if strength < MIN_IMPACT:
            return
        if axis == 1 and speed > 0:
            # Gravity alone can reach sqrt(2gh) from the top of the screen.
            # Allow for integration error so ordinary landing hops stay quiet.
            if strength < math.sqrt(2 * gravity / span) + .08:
                return
        edge = (('left', 'right'), ('top', 'bottom'))[axis][speed > 0]
        self.impacts.append(Impact(bounds, edge, abs(speed), strength))
        self.strongest = max(self.strongest, strength)


class DragMotion:
    def __init__(self):
        self.cancel()

    def cancel(self):
        self.held = self.moving = self.flying = False
        self.x = self.y = self.tx = self.ty = 0.0
        self.vx = self.vy = self.angle = self.angular_speed = 0.0
        self.stretch = self.stretch_speed = 0.0
        self.samples = deque(maxlen=96)
        self.bounds = None
        self.layout = None
        self.gravity = 0.0
        self.flight = None
        self.rebound = 1.
        self.ground_drag = 4.5

    @property
    def active(self):
        return (self.moving or self.flying or abs(self.angle) > .02
                or abs(self.angular_speed) > .05 or abs(self.stretch) > .0002
                or abs(self.stretch_speed) > .002)

    def begin(self, position, pointer, now):
        self.cancel()
        self.held = True
        self.x, self.y = self.tx, self.ty = tuple(map(float, position))
        self.samples.append((now, *pointer))

    def aim(self, target, pointer, now):
        self.moving = True
        self.tx, self.ty = map(float, target)
        if self.samples and self.samples[-1][1:] == tuple(pointer):
            return
        self.samples.append((now, *pointer))
        # Keep a short directional trail. A long hold before a flick must not
        # dilute the final movement, even when only two moves followed the hold.
        # A coalesced move can arrive just before release. Don't discard
        # the only point that gives this pair a measurable time span.
        while (len(self.samples) > 2 and self.samples[0][0] < now - .075
               and now - self.samples[1][0] >= MIN_SPAN):
            self.samples.popleft()

    def _pointer_velocity(self, now):
        if len(self.samples) < 2 or now - self.samples[-1][0] > .085:
            return 0.0, 0.0
        first, last = self.samples[0], self.samples[-1]
        # Work back to the last change of direction. A wind-up in the
        # opposite direction must not cancel the final sweep. Ignore jitter
        # until the sweep itself is long enough to measure.
        for i in range(len(self.samples)-2, 0, -1):
            prev, turn = self.samples[i-1], self.samples[i]
            dx, dy = last[1]-turn[1], last[2]-turn[2]
            if (last[0]-turn[0] >= MIN_SPAN and math.hypot(dx, dy) >= MIN_TRAVEL
                    and (turn[1]-prev[1])*dx + (turn[2]-prev[2])*dy < 0):
                first = turn
                break
        elapsed = now - first[0]
        if elapsed < MIN_SPAN or elapsed > .16:
            return 0.0, 0.0
        dx, dy = last[1] - first[1], last[2] - first[2]
        if math.hypot(dx, dy) < MIN_TRAVEL:
            return 0.0, 0.0
        return dx / elapsed, dy / elapsed

    def release(self, now, bounds, layout=None, preferences=None):
        self.held = self.moving = False
        self.bounds = bounds  # current work area, inset by the window size
        self.layout = None
        vx, vy = self._pointer_velocity(now)
        speed = math.hypot(vx, vy)
        self.flying = speed >= 180.0
        self.gravity = 0.0
        if speed >= FLICK_SPEED:
            self._launch(vx, vy, preferences)
        elif self.flying:
            self.vx, self.vy = vx*.6, vy*.6
        else:
            # Gentle placement is exact, even when the spring was still catching up.
            self.x, self.y = self.tx, self.ty
            self.vx = self.vy = 0.0
        self._contain(record=False)
        # Clamp spring lag to the release screen before opening the seams.
        self.layout = layout if self.flying else None
        self.stretch_speed = -.85

    @staticmethod
    def sling_vector(pull):
        """Return an opposing initial velocity before fitting the work area."""
        dx, dy = pull
        distance = math.hypot(dx, dy)
        if not math.isfinite(distance) or not distance:
            return 0., 0.
        factor = -SLING_MAX_SPEED / max(distance, SLING_MAX_PULL)
        return dx * factor, dy * factor

    def sling(self, pull, bounds, layout=None, preferences=None):
        """Launch from the held position. Only distance determines the impulse."""
        if not self.held:
            return False
        self.held = self.moving = False
        self.bounds = bounds
        self.vx = self.vy = 0.
        self._contain()
        vx, vy = self.sling_vector(pull)
        if not (vx or vy):
            return False
        self._launch(vx, vy, preferences)
        self.flying = bool(self.vx or self.vy)
        if self.flying:
            self.layout = layout
            self.stretch_speed = -.85
        return self.flying

    def _launch(self, vx, vy, preferences=None):
        # Snapshot on release so changing settings cannot alter an active flight.
        tuning = normalize_motion(preferences)
        self.rebound = tuning['rebound']
        self.ground_drag = 4.5 * tuning['friction']
        left, top, right, bottom = self.bounds
        width, height = right-left, bottom-top
        # Work-area spans per second keep throws useful on wide monitors.
        # Cap the gain on both axes while preserving the flick direction.
        gain = max(width, height) / FLICK_SPEED
        if vx:
            gain = min(gain, 2.6 * width / abs(vx))
        if vy:
            gain = min(gain, 3.4 * height / abs(vy))
        # Scale the original capped velocities, so saturated flicks stay
        # independent of differences in the pointer sampling interval.
        self.vx = vx * gain * tuning['strength']
        self.vy = vy * gain * tuning['strength']
        self.gravity = 3.6 * height * tuning['gravity']
        # Give a near-horizontal throw room to bounce even when it starts
        # exactly where the previous one landed. Aim for a modest first arc.
        if abs(vy) < abs(vx) * .25 and self.y > bottom - .35 * height:
            lift = min(self.y, bottom) - (bottom - .35 * height)
            self.vy = min(self.vy, -math.sqrt(2 * self.gravity * lift))
        self.flight = FlightStats(self.bounds) if self.vx or self.vy else None

    def _contain(self, *, record=True):
        if self.bounds is None:
            return
        for axis, (pos, vel) in enumerate((('x','vx'), ('y','vy'))):
            lo, hi = self.bounds[axis], self.bounds[axis+2]
            value = getattr(self, pos)
            if value < lo or value > hi:
                if self.layout:
                    passage = self.layout.passage(self.bounds, (self.x,self.y), axis,
                                                  -1 if value < lo else 1)
                    if passage is not None:
                        self.bounds, (self.x, self.y), ratio = passage
                        if self.flight and self.bounds != self.flight.end_bounds:
                            self.flight.route.append(self.bounds)
                        self.vx *= ratio
                        self.vy *= ratio
                        self.gravity *= ratio
                        continue
                setattr(self, pos, max(lo, min(value, hi)))
                speed = getattr(self, vel)
                if (value < lo and speed < 0) or (value > hi and speed > 0):
                    if record and self.flight:
                        self.flight.contact(self.bounds, axis, speed, self.gravity)
                    rebound, squash = .35, -.9
                    if self.gravity:
                        # Squash along the contact normal.
                        rebound, squash = (.82, 1.3) if pos == 'x' else (.66, -1.5)
                        rebound *= self.rebound
                    setattr(self, vel, -speed * rebound)
                    self.stretch_speed = squash

    def _on_floor(self):
        return self.y == self.bounds[3] and not (
            self.layout and self.layout.passage(self.bounds, (self.x,self.y), 1, 1))

    def _land(self):
        self.flying = False
        self.vx = self.vy = 0.0
        self.layout = None
        # A very slow glide may stop astride a seam. Save a fully visible position.
        self._contain()

    def _step_throw(self, h):
        grounded = self.vy == 0 and self._on_floor()
        self.vx *= math.exp(-(self.ground_drag if grounded else .32) * h)
        self.x += self.vx * h
        if not grounded:
            self.vy += self.gravity * h
            self.y += self.vy * h
        self._contain()
        # Stop bouncing when the next hop would be only a few pixels high.
        if self._on_floor() and abs(self.vy) < math.sqrt(8 * self.gravity):
            self.vy = 0.0
            if abs(self.vx) < 6:
                self._land()

    def step(self, dt):
        # Fixed small substeps keep fast mouse input and delayed timer ticks stable.
        remaining = min(.1, max(0.0, dt))
        while remaining > 1e-9:
            h = min(remaining, 1/240)
            remaining -= h
            if self.held and self.moving:
                self.vx += ((self.tx-self.x)*900 - 60*self.vx)*h
                self.vy += ((self.ty-self.y)*900 - 60*self.vy)*h
                self.x += self.vx*h
                self.y += self.vy*h
            elif self.flying and self.gravity:
                self._step_throw(h)
            elif self.flying:
                decay = math.exp(-6.5*h)
                self.x += self.vx*(1-decay)/6.5
                self.y += self.vy*(1-decay)/6.5
                self.vx *= decay
                self.vy *= decay
                self._contain()
                if math.hypot(self.vx,self.vy) < 6:
                    self._land()
            target_angle = max(-13.,min(13.,self.vx*.018)) if self.moving or self.flying else 0.
            target_stretch = min(.04,math.hypot(self.vx,self.vy)/20000) if self.moving else 0.
            self.angular_speed += ((target_angle-self.angle)*220 - self.angular_speed*18)*h
            self.angle += self.angular_speed*h
            self.angle = max(-14.,min(14.,self.angle))
            self.stretch_speed += ((target_stretch-self.stretch)*320-self.stretch_speed*15)*h
            self.stretch += self.stretch_speed*h
            self.stretch = max(-.06,min(.06,self.stretch))
        if not self.moving and not self.flying and not self.active:
            self.angle = self.angular_speed = self.stretch = self.stretch_speed = 0.
        return round(self.x), round(self.y)


def transform_frame(image, angle, stretch):
    """Transform the already-rendered character, preserving its current artwork."""
    if abs(angle) < .001 and abs(stretch) < .00001:
        return image
    from PIL import Image
    theta = math.radians(angle)
    sx, sy = 1-stretch*.55, 1+stretch
    a, b = math.cos(theta)/sx, math.sin(theta)/sx
    d, e = -math.sin(theta)/sy, math.cos(theta)/sy
    cx, cy = image.width/2, image.height/2
    return image.transform(image.size,Image.Transform.AFFINE,
        (a,b,cx-a*cx-b*cy,d,e,cy-d*cx-e*cy),Image.Resampling.BICUBIC)
