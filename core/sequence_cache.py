"""GUI-owned sequence memory accounting and least-recently-used eviction."""
from collections import OrderedDict

# Keep normal-size clips warm, but avoid decoding a large-size menu worth of
# frames at once. Evicted actions retain their resolution and reload on demand.
DEFAULT_BUDGET = 128 * 1024 * 1024


class SequenceCache:
    def __init__(self, rig, budget=DEFAULT_BUDGET):
        self.rig = rig
        self.budget = budget
        self.pinned = set()
        self.recent = OrderedDict()
        self.reservations = {}
        self.evicted = []

    @staticmethod
    def estimate(meta):
        w, h = meta['store']
        return w * h * 4 * meta['count']

    def snapshot(self):
        rgba = {n: sum(im.width * im.height * 4 for im in frames)
                for n, frames in self.rig.seqs.items() if frames}
        # A premultiply entry retains its source image too. Eviction clears it.
        premultiplied = sum(entry[1].nbytes for entry in self.rig._seq_pre.values())
        reserved = sum(self.reservations.values())
        return dict(rgba=rgba, premultiplied=premultiplied, reserved=reserved,
                    total=sum(rgba.values()) + premultiplied + reserved,
                    budget=self.budget, pinned=sorted(self.pinned),
                    over_budget=sum(rgba.values()) + premultiplied + reserved > self.budget)

    def touch(self, name):
        self.recent.pop(name, None)
        self.recent[name] = None

    def trim(self, extra=0, protect=()):
        protected = self.pinned | set(protect)
        for name in self.rig.seqs:
            if self.rig.seqs[name] and name not in self.recent:
                self.recent[name] = None
        while self.snapshot()['total'] + extra > self.budget:
            victim = next((n for n in self.recent if n not in protected
                           and self.rig.seqs.get(n)), None)
            if victim is None:
                return False
            self.rig.seqs[victim] = None
            self.rig._seq_pre.clear()
            self.recent.pop(victim, None)
            self.evicted.append(victim)
            self.evicted[:] = self.evicted[-32:]
        return True

    def reserve(self, key, meta, necessary=False):
        amount = self.estimate(meta)
        # Four interpolation arrays may each use float32 RGBA. Reserve that
        # headroom while decoding, rather than spending the whole budget on PNGs.
        blend = meta['store'][0] * meta['store'][1] * 16 * 4
        # Prewarming is opportunistic: never discard a ready interaction to
        # prepare a less important clip, including one that cannot fit alone.
        # Real foreground requests still reclaim least-recently-used frames.
        # Keep a quarter free for foreground decoding/interpolation instead of
        # filling every spare byte again immediately after a large-size request.
        prewarm_limit = self.budget * 3 // 4
        if not necessary and self.snapshot()['total'] + amount + blend > prewarm_limit:
            return False
        if not self.trim(amount + blend, protect=(key[1],)):
            # An oversized user action may load exclusively, never four at once.
            if not necessary or self.reservations:
                return False
        self.reservations[key] = amount + blend
        return True

    def publish(self, name):
        self.touch(name)
        self.trim(protect=(name,))
