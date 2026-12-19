"""Shared sequence facts, behavioral roles and validation; independent of Qt and Rig."""
from dataclasses import dataclass, replace
import json
import math
import os
from pathlib import Path
import re

RIG_DIR=Path(__file__).resolve().parent.parent/'rig'

# Only the stable keys are saved. Category and context do not grant playback
# permission (e.g. a sleep clip never joins the ordinary rotation).
CATEGORIES = {
    'daily': '日常小动作', 'food': '吃喝', 'play': '玩耍', 'focus': '专注',
    'comfort': '安慰', 'interaction': '互动', 'bedtime': '睡前',
}

CONTEXT_ACTIONS = {
    'morning': ('rehearse_hello',),
    'return': ('seat_for_you',),
    'focus_complete': ('self_award',),
    'task_complete': ('quiet_applause',),
    'work_break': ('stretch', 'drink_water'),
    'lunch': ('hot_bun', 'big_rice_ball', 'endless_noodle'),
    'tea': ('sneak_cake', 'cotton_kiss'),
    'late': ('self_comfort',),
    'head_pat': ('draw_heart',),
    'no_interaction': ('borrow_courage', 'shy_peek'),
    'thrown': ('not_scared',),
    'bedtime': ('dream_blanket',),
}

_CATEGORY_CLIPS = {
    'daily': ('sit_down', 'walk_left', 'stretch', 'scarf_nuzzle', 'march_in_place',
              'wait_bloom', 'treasure_paper', 'timely_rain', 'crooked_bow', 'heavy_pumpkin',
              'measure_today', 'rest_before_trip', 'light_weight', 'leaf_fan', 'expr_demo'),
    'food': ('drink_water', 'sneak_cake', 'share_cookie', 'stretch_cheese', 'sour_orange',
             'hot_bun', 'last_popcorn', 'cotton_kiss', 'perfect_pudding', 'pancake_flip',
             'extra_drink', 'cream_secret', 'endless_noodle', 'big_rice_ball', 'donut_spot',
             'icecream_offer', 'tomorrow_candy'),
    'play': ('hop', 'tumble', 'blow_bubbles', 'watch_paper_plane', 'practice_fierce',
             'keep_cloud', 'paint_accident', 'not_scared', 'almost_magic', 'shadow_friend',
             'bubble_mirror', 'crooked_tower', 'plane_returns', 'tiny_balloon', 'tiny_shop',
             'tiny_conductor', 'crumb_detective', 'ladybug_guest'),
    'focus': ('typing_still', 'self_award', 'stamp_today', 'eraser_line', 'upside_book'),
    'comfort': ('borrow_courage', 'bottle_wish', 'bad_mood_bin', 'self_comfort',
                'worry_drawer', 'snail_patience'),
    'interaction': ('wave', 'drag_held', 'patpat', 'shy_peek', 'peek', 'rehearse_hello',
                    'draw_heart', 'hidden_bouquet', 'shell_secret', 'seat_for_you',
                    'quiet_applause', 'precious_pebble'),
    'bedtime': ('yawn', 'sleep_down', 'doze_loop', 'pillow_check', 'dream_blanket'),
}
_CATEGORY_BY_NAME = {name: key for key, names in _CATEGORY_CLIPS.items() for name in names}

# Names and labels for the third story batch. Playback and menus share this list.
STORY_BATCH3 = {
    'draw_heart': '画一颗心给你',
    'share_cookie': '饼干分你一半',
    'stretch_cheese': '拉得太长的芝士',
    'sour_orange': '酸到装不住',
    'hot_bun': '烫嘴也舍不得',
    'last_popcorn': '最后一颗爆米花',
    'cotton_kiss': '棉花糖亲了脸',
    'perfect_pudding': '布丁必须端正',
    'pancake_flip': '煎饼翻面挑战',
    'crooked_bow': '蝴蝶结不听话',
    'paint_accident': '小画家的最后一笔',
    'heavy_pumpkin': '其实拿不动',
    'not_scared': '我没有被吓到',
    'almost_magic': '魔术差一点成功',
    'extra_drink': '多准备了一份',
    'borrow_courage': '借你一点勇气',
    'hidden_bouquet': '花束藏不住',
    'stamp_today': '给今天画个句号',
    'pillow_check': '睡前检查小枕头',
    'bottle_wish': '把愿望折起来',
    'shadow_friend': '影子怎么学我',
    'bubble_mirror': '抓到的是自己',
    'shell_secret': '贝壳里的秘密',
    'crooked_tower': '积木歪了也很好',
    'plane_returns': '纸飞机飞回来',
    'tiny_balloon': '没吹起来的气球',
}


STORY_BATCH4 = {
    'cream_secret': '先舔一下奶油',
    'endless_noodle': '面条怎么还没完',
    'big_rice_ball': '这一口有点大',
    'donut_spot': '给甜甜圈挑位置',
    'eraser_line': '橡皮屑也要排队',
    'tiny_shop': '小小营业员',
    'upside_book': '这一页看懂了',
    'measure_today': '量一下今天',
    'tiny_conductor': '指挥一场大音乐',
    'rest_before_trip': '出发前已经累了',
    'light_weight': '重量级选手',
    'crumb_detective': '侦探找到答案了',
    'seat_for_you': '给你留个位置',
    'icecream_offer': '你也来一口吗',
    'bad_mood_bin': '接住你的坏心情',
    'quiet_applause': '悄悄给你鼓掌',
    'ladybug_guest': '瓢虫选中了我',
    'leaf_fan': '落叶的正确用途',
    'snail_patience': '蜗牛慢慢来',
    'precious_pebble': '一颗石头的待遇',
    'self_comfort': '今天也辛苦了',
    'worry_drawer': '烦恼暂时下班',
    'tomorrow_candy': '给明天留一颗糖',
    'dream_blanket': '把好梦铺平',
}


@dataclass(frozen=True)
class SequenceSpec:
    name: str
    roles: tuple[str,...]
    state: str = 'accepted'
    entry: str = 'standing'
    exit: str = 'standing'
    modes: tuple[str,...] = ('once',)
    interrupt: str = 'fade'
    category: str = 'daily'
    contexts: tuple[str, ...] = ()
    # The current character has an asymmetric hair clip and chest badge.
    # Only allow mirroring after a per-clip review, including any lettering.
    mirror_allowed: bool = False
    movement: tuple[int, int] | None = None  # step frames, zero-based [start, stop)
    prop_cleanup: str = 'none'


_CLIP_PROPS = (set(STORY_BATCH3) | set(STORY_BATCH4) | {
    'drink_water', 'blow_bubbles', 'watch_paper_plane', 'self_award', 'keep_cloud',
    'sneak_cake', 'wait_bloom', 'treasure_paper', 'timely_rain',
}) - {'not_scared', 'quiet_applause', 'self_comfort'}


def _annotate(spec):
    """Append selection facts without changing the original roles or transitions."""
    return replace(spec, category=_CATEGORY_BY_NAME[spec.name],
                   contexts=tuple(k for k, names in CONTEXT_ACTIONS.items() if spec.name in names),
                   prop_cleanup='clip_end' if spec.name in _CLIP_PROPS else spec.prop_cleanup)


EPISODE_CATEGORIES = {
    'story_snack': 'food', 'story_fishing': 'play', 'story_reading': 'focus',
    'story_gaming': 'play', 'story_drawing': 'play', 'story_music': 'play',
    'story_study': 'focus', 'story_sleep': 'bedtime',
}


SPECS={s.name:_annotate(s) for s in [
    SequenceSpec('wave',('menu','body','auto','greet')),
    SequenceSpec('sit_down',('menu','body','auto')),
    SequenceSpec('hop',('menu',)),
    SequenceSpec('drag_held',('drag',),modes=('loop',)),
    SequenceSpec('patpat',('menu','head')),
    SequenceSpec('shy_peek',('menu','head')),
    SequenceSpec('tumble',('menu',),state='experimental'),
    SequenceSpec('walk_left',('menu',),state='experimental',movement=(6,26)),
    SequenceSpec('stretch',('menu','auto'),state='experimental'),
    SequenceSpec('drink_water',('menu','auto'),state='experimental'),
    SequenceSpec('blow_bubbles',('menu',),state='experimental'),
    SequenceSpec('scarf_nuzzle',('menu',),state='experimental'),
    SequenceSpec('march_in_place',('menu',),state='experimental',movement=(34,131)),
    SequenceSpec('watch_paper_plane',('menu',),state='experimental'),
    SequenceSpec('practice_fierce',('menu',),state='experimental'),
    SequenceSpec('self_award',('menu',),state='experimental'),
    SequenceSpec('keep_cloud',('menu',),state='experimental'),
    SequenceSpec('sneak_cake',('menu',),state='experimental'),
    SequenceSpec('wait_bloom',('menu',),state='experimental'),
    SequenceSpec('treasure_paper',('menu',),state='experimental'),
    SequenceSpec('rehearse_hello',('menu',),state='experimental'),
    SequenceSpec('timely_rain',('menu',),state='experimental'),
    *(SequenceSpec(name,('menu',),state='experimental') for name in STORY_BATCH3),
    *(SequenceSpec(name,('menu',),state='experimental') for name in STORY_BATCH4),
    SequenceSpec('typing_still',('menu','typing'),modes=('once','loop'),prop_cleanup='on_exit'),
    SequenceSpec('peek',('menu',)),
    SequenceSpec('yawn',('menu','sleep')),
    SequenceSpec('sleep_down',('sleep',),exit='lying'),
    SequenceSpec('doze_loop',('sleep',),entry='lying',exit='lying',modes=('loop',)),
    SequenceSpec('expr_demo',('offline',),state='tool-only'),
]}
for _name, _category in EPISODE_CATEGORIES.items():
    SPECS[_name] = SequenceSpec(_name, ('menu',), category=_category, prop_cleanup='clip_end')


def frame_files(directory, *, signature=None):
    directory = Path(directory)
    indexed=[]
    with os.scandir(directory) as entries:
        for entry in entries:
            if not entry.name.lower().endswith('.png'):
                continue
            match=re.fullmatch(r'f_?(\d+)\.png',entry.name)
            if match is None:
                raise ValueError('Unexpected frame name: '+entry.name)
            # Windows supplies size and mtime with the directory listing.
            stat = entry.stat() if signature is not None else None
            indexed.append((int(match[1]), directory / entry.name, stat))
    if len({i for i,_,_ in indexed})!=len(indexed):
        raise ValueError('Duplicate numeric frame index')
    indexed.sort()
    if signature is not None:
        signature.extend((str(p), stat.st_size, stat.st_mtime_ns) for _,p,stat in indexed)
    return [p for _,p,_ in indexed]


def validate_metadata(directory,deep=False,*,read_frame=None,signature=None):
    directory=Path(directory)
    meta=json.loads((directory/'meta.json').read_text(encoding='utf-8'))
    if not isinstance(meta,dict):
        raise ValueError('Metadata must be an object')
    box=meta.get('box')
    if not isinstance(box,list) or len(box)!=4:
        raise ValueError('box must have four coordinates')
    if not all(isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v) for v in box):
        raise ValueError('box contains invalid coordinates')
    if box[0]<0 or box[1]<0 or box[2]<=0 or box[3]<=0:
        raise ValueError('box dimensions must be positive')
    fps=meta.get('fps')
    if isinstance(fps,bool) or not isinstance(fps,(int,float)) or not math.isfinite(fps) or fps<=0:
        raise ValueError('fps must be a positive finite number')
    files=frame_files(directory, signature=signature)
    if not files:
        raise ValueError('No sequence frames')
    count=meta.get('count')
    if isinstance(count,bool) or not isinstance(count,int) or count!=len(files):
        raise ValueError(f'count={count!r} does not match {len(files)} files')
    fit=meta.get('fit_box')
    if 'fit_space' in meta and (meta['fit_space']!='canvas' or fit is None):
        raise ValueError('Invalid standing coordinate space')
    if fit is not None:
        if (not isinstance(fit,list) or len(fit)!=4 or
            not all(isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v) for v in fit) or
            fit[2]<=fit[0] or fit[3]<=fit[1]):
            raise ValueError('Invalid fit_box')
    if deep:
        from io import BytesIO
        from PIL import Image
        reference=None
        for p in files:
            # An inspector can hash the exact bytes being verified in this pass.
            source = BytesIO(p.read_bytes() if read_frame is None else read_frame(p))
            with Image.open(source) as image:
                if reference is None:
                    reference=image.size
                if image.size!=reference:
                    raise ValueError('Inconsistent image dimensions: '+p.name)
                if box[0]+box[2]>image.width or box[1]+box[3]>image.height:
                    raise ValueError('box exceeds actual image dimensions: '+p.name)
                image.verify()
    return meta,files


def scan_sequences(rig_dir,deep=False,*,signatures=None):
    entries,errors={},{}
    root=Path(rig_dir)/'seq'
    if not root.is_dir():
        return entries,errors
    directories = sorted(p for p in root.iterdir() if p.is_dir())

    def inspect(directory):
        signature = [] if signatures is not None else None
        try:
            return validate_metadata(directory, deep, signature=signature), None, signature
        except (OSError,ValueError,TypeError,KeyError) as exc:
            return None, str(exc), None

    def collect(results):
        for directory, (entry, error, signature) in zip(directories, results):
            if error is None:
                entries[directory.name] = entry
                if signatures is not None:
                    signatures[directory.name] = signature
            else:
                errors[directory.name] = error

    if deep and len(directories) > 1:
        # Verify every original PNG. Overlap reads across independent clips,
        # with one open frame per worker and deterministic catalogue order.
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=8) as workers:
            collect(workers.map(inspect, directories))
    else:
        collect(map(inspect, directories))
    return entries,errors


def sequence_fps(name,fallback,rig_dir=RIG_DIR):
    try:
        meta=json.loads((Path(rig_dir)/'seq'/name/'meta.json').read_text(encoding='utf-8'))
        fps=float(meta['fps'])
        return fps if math.isfinite(fps) and fps>0 else fallback
    except (OSError,ValueError,KeyError,TypeError):
        return fallback


def menu_groups(rows):
    accepted,experimental=[],[]
    for label,factory in rows:
        action=factory()
        spec=SPECS.get(action.name)
        (experimental if spec is not None and spec.state=='experimental' else accepted).append((label,factory))
    return accepted,experimental


def runtime_sequence_files(rig_dir):
    entries,errors=scan_sequences(rig_dir)
    files=[]
    for name,spec in SPECS.items():
        if name not in entries:
            if spec.state=='accepted':
                raise ValueError('Cannot package accepted sequence '+name+': '+errors.get(name,'missing'))
            continue
        if name.startswith('story_'):
            continue  # Story manifests and their frames are collected together below.
        _,frames=entries[name]
        files.extend([Path(rig_dir)/'seq'/name/'meta.json',*frames])
    from concurrent.futures import ThreadPoolExecutor
    from .story_catalog import inspect_runtime_bundle
    parents = sorted(p for p in (Path(rig_dir)/'seq').glob('story_*') if p.is_dir())
    with ThreadPoolExecutor(max_workers=4) as pool:
        for directory, bundle in zip(parents, pool.map(inspect_runtime_bundle, parents)):
            _, frames = entries[bundle.name]
            files.extend([directory/'meta.json', directory/'story.json', *frames])
    return files
