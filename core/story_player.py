"""Single sequence and one clock per run, including every branch."""
from functools import partial
from pathlib import Path
import random
import uuid

from .anim_skel import FrameSeq
from .sequence_catalog import SPECS, SequenceSpec
from .story_catalog import CARDS, read_bundle


class StoryAction(FrameSeq):
    def __init__(self, bundle, ending=None, *, preview=False, rng=None):
        super().__init__(bundle.name,bundle.count,bundle.fps,tag='story',record_effect=False)
        self.bundle = bundle
        self.card = CARDS[bundle.key]
        if ending is not None and ending not in self.card.endings:
            raise ValueError('Unknown story ending')
        self.preview = preview
        self.rng = rng or random.Random()
        self.requested = ending
        self.generation = None
        self.reset()

    def reset(self):
        super().reset()
        self.run_id = uuid.uuid4().hex
        self.ending = None
        self.repeats = 3
        self.duration = float('inf')

    def length(self, part):
        start, end = self.bundle.ranges[part]
        return end-start

    def _choose(self):
        if self.bundle.key == 'snack':
            return self.requested or 'empty'
        if self.bundle.key == 'fishing' and not self.requested:
            draw = self.rng.random()
            return ('fish' if draw < .60 else 'boot' if draw < .80
                    else 'nothing' if draw < .90 else 'heart')
        return self.requested or self.rng.choice(self.card.endings)

    def accompany(self):
        self.repeats = self.bundle.max_loops

    def finish_loop(self):
        if not self.ending:
            cursor = max(0., self.elapsed*self.fps-self.length('enter'))
            self.repeats = 1 + int(cursor // self.length('loop'))

    def clickable(self):
        part, frame = self.segment
        return (not self.preview and self.ending is None and self.bundle.click is not None
                and part == 'loop' and self.bundle.click[0] <= frame < self.bundle.click[1])

    def reveal(self):
        if not self.clickable():
            return False
        self.requested = 'hide'
        self.repeats = 1 + int((self.elapsed*self.fps-self.length('enter')) // self.length('loop'))
        return True

    @property
    def end_at(self):
        return self.length('enter') + self.repeats*self.length('loop')

    def advance(self, dt):
        super().advance(dt)
        if self.ending is None and self.elapsed*self.fps >= self.end_at:
            self.ending = self._choose()
            self.duration = ((self.end_at+self.length(self.ending)+self.length('exit'))/self.fps
                             + self.FADE)

    @property
    def segment(self):
        frame = self.elapsed*self.fps
        if frame < self.length('enter'):
            return 'enter',frame
        if self.ending is None:
            return 'loop',(frame-self.length('enter')) % self.length('loop')
        frame -= self.end_at
        if frame < self.length(self.ending):
            return self.ending,frame
        return 'exit',frame-self.length(self.ending)

    def sample(self, t=None):
        part, frame = self.segment
        start,end = self.bundle.ranges[part]
        # Never interpolate with the adjacent branch's first frame.
        return {'__frame.seq':self.name,'__frame.idx':min(end-1.,start+max(0.,frame)),
                '__frame.wrap':0.,'__frame.only':1.,'__frame.alpha':1.}


class StoryMemory:
    """No persistence and no recursive follow-ups."""
    def __init__(self):
        self.last_run = None
        self.clear()

    def complete(self, action, now):
        if (not isinstance(action, StoryAction) or action.preview or not action.ending
                or action.run_id == self.last_run or action.bundle.key != 'snack'
                or action.elapsed < action.duration - action.FADE):
            return
        self.last_run = action.run_id
        self.until = now + 120

    def candidates(self, now, allowed):
        if now >= self.until:
            self.clear()
            return ()
        return tuple(key for key in ('wipe_mouth','pat_belly') if key in allowed)

    def clear(self):
        self.until = 0.

    def consume(self):
        self.clear()


def discover(rig):
    """One entry per complete parent, never a menu item for a segment."""
    found = {}
    for key in (*CARDS,'sleep_pillow'):
        name = 'story_'+key
        info = rig._seq_meta.get(name)
        if not info:
            continue
        try:
            bundle,_ = read_bundle(Path(info['dir']),info)
        except (OSError,ValueError,TypeError,KeyError):
            continue
        found[name] = bundle
        SPECS.setdefault(name, SequenceSpec(name,('menu',),category='play',prop_cleanup='clip_end'))
    return found


def factories(bundles):
    return tuple(('抱枕入睡' if b.variant=='_pillow' else CARDS[b.key].title,
                  partial(StoryAction,b)) for b in bundles.values())
