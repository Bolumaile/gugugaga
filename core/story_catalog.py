"""One parent sequence per story. All ranges share the same unscaled anchor."""
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import re

from PIL import Image, ImageChops


# The owner selected these specific desktop renders after reviewing the raw
# inspection results. The source gate still rejects all eight original takes.
# Each digest commits to the cuts, full output hash list and original defects.
REVIEWED_RENDERS = {
    'story_snack': '2bb67139ea90fe4921bed341c76bf47c66a9f8857b9ff9ad07e5cd3156ef35b1',
    'story_fishing': '757e32a27b89b2ab096e10224d337e389096ca2e00becddde3e9fc0455b299aa',
    'story_reading': 'eef82f7532b7ce50a8ae880294fd82051fff88f512b7d82eae1b844cb76391b0',
    'story_gaming': 'c5ca7cee676c95789d8c9bd3588af90200b010ffcbc46db1b36a0b480423c86d',
    'story_drawing': '9c3e99c637a57f14ad46b092078f0dd6d17b7b23fe213dde4a9dcbbec17a6453',
    'story_music': '9dfa75dbd03631cead4196852056db2f23beb74430492a9d19bdb6f38af67008',
    'story_study': '415d44ad13ceb5616beece02a3dc847b331b30bda6bd67c17e85a30cdd0e1483',
    'story_sleep': '2a591eb1f9691ef8e67768b3afed0d73b3a6ef044972f625da7b3a929eed679a',
}


@dataclass(frozen=True)
class Card:
    title: str
    endings: tuple
    prop: str
    limit: int = 36
    fallback: str = 'playlist'
    interrupt_pose: str = 'standing'
    mirror: bool = False


CARDS = {
    'snack': Card('偷吃被发现', ('empty','hide'), '零食袋'),
    'fishing': Card('钓到了什么', ('fish','boot','nothing','heart'), '鱼竿和浮漂'),
    'reading': Card('看书', ('close','upside_down'), '书'),
    'gaming': Card('玩游戏', ('win','lose'), '游戏机'),
    'drawing': Card('画画', ('picture','heart'), '画板和笔'),
    'music': Card('听音乐', ('nod',), '耳机'),
    'study': Card('专注学习', ('stretch',), '书桌和文具', 10800),
    'sleep': Card('铺好被子', ('wake',), '被子', 86400, 'sleep_down'),
}


@dataclass(frozen=True)
class Bundle:
    key: str
    fps: float
    count: int
    ranges: dict
    click: tuple | None = None
    variant: str = ''

    @property
    def name(self):
        return 'story_'+self.key+self.variant

    @property
    def max_loops(self):
        from .anim_skel import FrameSeq
        def duration(part):
            start,end = self.ranges[part]
            return end-start
        card = CARDS[self.key]
        fixed = duration('enter')+duration('exit')+max(map(duration,card.endings))
        frames = math.floor((card.limit-FrameSeq.FADE)*self.fps)
        return (frames-fixed)//duration('loop')


def require(test, reason):
    if not test:
        raise ValueError(reason)


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read_bundle(folder, meta):
    """Cheap structural check at startup. Offline verification is separate."""
    manifest = (folder/'story.json').read_bytes()
    row = json.loads(manifest.decode('utf-8'))
    require(isinstance(row,dict), 'Invalid story')
    if 'batch' in row:
        require(hashlib.sha256(manifest).hexdigest()==REVIEWED_RENDERS.get(folder.name),
                'Changed release manifest')
    key = row.get('key')
    variant = '_pillow' if key=='sleep' and folder.name=='story_sleep_pillow' else ''
    require(isinstance(key,str) and key in CARDS and folder.name=='story_'+key+variant, 'Unknown parent')
    require(row.get('reviewed') is True and row.get('fps')==meta['fps'], 'Review or cadence missing')
    ranges = row.get('ranges')
    require(isinstance(ranges,dict) and set(ranges)=={'enter','loop','exit',*CARDS[key].endings},
            'Incomplete story')
    def interval(pair,limit):
        require(isinstance(pair,list) and len(pair)==2 and all(type(i) is int for i in pair)
                and 0 <= pair[0] < pair[1] <= limit, 'Invalid interval')
        return tuple(pair)
    bounds = {part:interval(values,meta['count']) for part,values in ranges.items()}
    indices = [i for pair in bounds.values() for i in range(*pair)]
    require(sorted(indices)==list(range(meta['count'])), 'Missing or reused frame')
    start, end = bounds['loop']
    click = interval(row.get('click'), end-start) if key=='snack' else None
    require(key=='snack' or not row.get('click'), 'Unexpected input window')
    bundle = Bundle(key,meta['fps'],meta['count'],bounds,click,variant)
    require(bundle.max_loops >= 3, 'Story exceeds time limit')
    return bundle,row


def _mask(path):
    with Image.open(path) as image:
        require(image.mode=='RGBA', 'RGBA required')
        alpha = image.getchannel('A')
        mask = alpha.point(lambda value: 255 if value >= 64 else 0)
        box = mask.getbbox()
        require(box and min(box[0],box[1],mask.width-box[2],mask.height-box[3])>0,
                'Empty or clipped alpha')
        return mask


def _check_seam(first,last):
    require(first.size==last.size, 'Mismatched canvas')
    area = ImageChops.lighter(first,last).histogram()[255]
    common = ImageChops.darker(first,last).histogram()[255]
    require(area>0 and common/area>=.88,'Silhouette mismatch')
    a,b = first.getbbox(),last.getbbox()
    height = a[3]-a[1]
    require(abs(a[0]+a[2]-b[0]-b[2]) <= .06*height, 'Horizontal drift')
    def feet(mask,box):
        band = mask.crop((0,max(0,box[3]-max(1,height//20)),mask.width,box[3])).getbbox()
        return (band[0]+band[2])/2
    require(abs(feet(first,a)-feet(last,b))<=.025*height,'Foot drift')


def inspect_bundle(folder, source=None, anchor=None, *, packed=None):
    """Strict intake for new material, including the unmodified source margins."""
    return _inspect(folder,source,anchor,packed,release_digest=None)


def inspect_runtime_bundle(folder, *, packed=None):
    """Check the selected final render, or run strict intake for any new story."""
    return _inspect(folder,None,None,packed,REVIEWED_RENDERS.get(Path(folder).name))


def _inspect(folder, source, anchor, packed, release_digest):
    from io import BytesIO
    from .sequence_catalog import validate_metadata
    folder = Path(folder)
    meta, frames = validate_metadata(folder)
    bundle, row = read_bundle(folder, meta)
    require([int(re.search(r'\d+',p.stem)[0]) for p in frames]==list(range(len(frames))),
            'Numbering must start at zero')
    for field, original in (('source',source),('anchor',anchor)):
        code = row.get(field)
        require(isinstance(code,str) and re.fullmatch('[a-f0-9]{64}',code),'Invalid identity')
        if original is not None:
            require(digest(original)==code,'Source mismatch')
    ref = row.get('anchor_frame')
    require(type(ref) is int and ref in range(*bundle.ranges['enter']), 'Invalid standing anchor')
    require(row['anchor']==digest(frames[ref]),'Wrong anchor frame')
    margins = row.get('raw_margin')
    if release_digest is None:
        require(isinstance(margins,list) and len(margins)==4 and all(
            type(v) in (int,float) and .10<=v<.5 for v in margins), 'Raw margin below 10%')
    else:
        require(digest(folder/'story.json') == release_digest and row.get('raw_safe') is False
                and min(margins) < .10, 'Unrecognized render or changed source report')
    require(isinstance(row.get('keying'),dict) and row['keying']
            and isinstance(row.get('defects'),list), 'Missing conversion history')
    runtime = [folder/'meta.json',*frames]
    if packed is not None:
        require(set(runtime+[folder/'story.json'])<=set(packed),'Missing runtime file')
    ends = {i for start,end in bundle.ranges.values() for i in (start,end-1)}
    masks = {}
    # Hash, alpha-check and PNG-verify the very same bytes in one disk pass.
    outputs = {'meta.json':digest(folder/'meta.json')}
    positions = {path:index for index,path in enumerate(frames)}
    def read_frame(path):
        data = path.read_bytes()
        outputs[path.name] = hashlib.sha256(data).hexdigest()
        mask = _mask(BytesIO(data))
        index = positions[path]
        if index in ends or index == ref:
            masks[index] = mask
        return data
    verified = validate_metadata(folder, deep=True, read_frame=read_frame)
    require(verified==(meta,frames), 'Sequence changed during inspection')
    require(row.get('outputs')==outputs, 'Output hash mismatch')
    def seam(left,right):
        _check_seam(masks[bundle.ranges[left][1]-1],masks[bundle.ranges[right][0]])
    seam('enter','loop')
    seam('loop','loop')
    for ending in CARDS[bundle.key].endings:
        seam('loop',ending)
        seam(ending,'exit')
    _check_seam(masks[ref],masks[bundle.ranges['exit'][1]-1])
    return bundle
