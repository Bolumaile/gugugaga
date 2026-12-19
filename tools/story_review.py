"""Check cuts against *uncropped* RGBA takes. Does not publish or grant approval."""
import argparse
import json
from pathlib import Path
import sys

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.sequence_catalog import frame_files
from core.story_catalog import CARDS, _check_seam, require
from tools.seq_accept_check import EDGE_MARGIN


def review_cuts(key, paths, ranges, click=None):
    """Use zero-based half-open source ranges. Trim gaps still count for margins."""
    require(isinstance(key, str) and key in CARDS, 'Unknown story')
    endings = CARDS[key].endings
    require(isinstance(ranges, dict) and set(ranges) == {'enter', 'loop', 'exit', *endings},
            'Missing or unknown segment')

    def valid(pair, limit):
        return (isinstance(pair, list) and len(pair) == 2 and
                all(type(i) is int for i in pair) and 0 <= pair[0] < pair[1] <= limit)

    require(all(valid(pair, len(paths)) for pair in ranges.values()), 'Bad source interval')
    cuts = sorted(ranges.values())
    require(all(a[1] <= b[0] for a, b in zip(cuts, cuts[1:])), 'Overlapping source cuts')
    start, end = ranges['loop']
    require(valid(click, end-start) if key == 'snack' else click is None, 'Bad click range')
    require(len(set(paths)) == len(paths), 'Duplicate frame')
    boundary = {i for start, end in cuts for i in (start, end-1)}
    masks = {}
    size = None
    margin = [1.0] * 4
    touching = []
    for i, path in enumerate(paths):
        with Image.open(path) as image:
            size = size or image.size
            require(image.size == size and image.mode == 'RGBA', f'Invalid frame {i}')
            alpha = image.getchannel('A')
            box = alpha.getbbox()
            require(box and alpha.getextrema()[1] >= 64, f'Empty frame {i}')
            x, y, right, bottom = box
            w, h = size
            edges = [x/w, y/h, (w-right)/w, (h-bottom)/h]
            margin = list(map(min, margin, edges))
            if min(edges) == 0:
                touching.append(i)
            if i in boundary:
                masks[i] = alpha.point(lambda value: 255 if value >= 64 else 0)

    seams = []

    def compare(a, b):
        reason = ''
        try:
            _check_seam(masks[a], masks[b])
        except ValueError as error:
            reason = str(error)
        seams.append(dict(frames=[a, b], ok=not reason, reason=reason))

    compare(ranges['enter'][1]-1, start)
    compare(end-1, start)
    for name in endings:
        compare(end-1, ranges[name][0])
        compare(ranges[name][1]-1, ranges['exit'][0])
    compare(ranges['enter'][0], ranges['exit'][1]-1)
    return dict(raw_margin=margin, raw_safe=min(margin) >= EDGE_MARGIN,
                touching=touching, seams=seams)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('raw', type=Path)
    parser.add_argument('cuts', type=Path)
    args = parser.parse_args()
    draft = json.loads(args.cuts.read_text(encoding='utf-8'))
    paths = frame_files(args.raw)
    require(type(draft['count']) is int and draft['count'] == len(paths), 'Unexpected frame count')
    require(all(path.name == f'f_{i:04d}.png' for i, path in enumerate(paths)),
            'Expected contiguous numbering from f_0000.png')
    result = review_cuts(draft['key'], paths, draft['ranges'], draft.get('click'))
    print(json.dumps(result, indent=2))
    return int(not result['raw_safe'] or not all(s['ok'] for s in result['seams']))


if __name__ == '__main__':
    sys.exit(main())
