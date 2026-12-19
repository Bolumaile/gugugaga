"""Reassemble the reviewed 180 px lossless story renders in a fresh staging directory.

Usage: python tools/import_story_episodes.py assets/gen/story-episodes-20261214 OUTPUT
The original source inspection remains in the ledger, including its failed raw gate.
"""
import argparse
import json
from pathlib import Path
import sys

from PIL import Image, ImageChops

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core.story_catalog import CARDS, digest, require, _check_seam, _mask


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def write(path, value):
    with path.open('x', encoding='utf-8', newline='\n') as stream:
        json.dump(value, stream, indent=2, ensure_ascii=False)
        stream.write('\n')


def soften_reflection(frame):
    """Fade the pool reflection below its waterline, keeping splashes opaque."""
    alpha = frame.getchannel('A')
    for y in range(236, 243):
        region = (150, y, 223, y+1)
        strength = min(1, (y-235)/6)
        # Smoothly reduce spill in the translucent part of the reflection.
        band = alpha.crop(region).point(
            lambda a: round(a * (1 - strength * max(0, 1 - a/224))))
        alpha.paste(band, region)
    frame.putalpha(alpha)


def assemble(base, dest, key, approved):
    master = base/key
    edited = key == 'fishing'
    source = master/'recut' if edited else master
    require(digest(master/'source.mp4') == approved['source_sha256'], 'Original video changed')
    require(digest(master/'matting.json') == approved['master_ledger_sha256'], 'Frame ledger changed')
    if edited:
        require(digest(source/'cuts.json') == approved['recut']['map_sha256'], 'Edit list changed')
    cut = read(source/'cuts.json')
    timing = cut['frame_map'] if edited else read(master/'matting.json')['frames']
    original = cut['ranges']
    expected = approved['recut']['ranges'] if edited else approved['source_cuts']
    require(original == expected and cut.get('click') == approved['click'], 'Unreviewed cut')
    layout = read(master/'native-preview.json')
    x,y = layout['position']
    w,h = layout['size']
    row = {}
    indices = []
    for part in ('enter','loop',*CARDS[key].endings,'exit'):
        start = len(indices)
        indices.extend(range(*original[part]))
        row[part] = [start,len(indices)]
    require(len(set(indices)) == len(indices) and indices[0] == 0, 'Invalid source order')
    if key == 'sleep':
        # Keep the blanket's last motes in the wake shot. Begin the exit
        # once both feet are visible. Source order and timing are unchanged.
        row['wake'][1] = row['exit'][0] = 279
    frames = {}
    for ending in CARDS[key].endings:
        path = source/(ending+('.webp' if edited else '-original.webp'))
        proof = approved['previews'][ending]
        require(digest(path) == proof['sha256'], 'Unreviewed preview')
        route = [i for part in ('enter','loop','loop','loop',ending,'exit')
                 for i in range(*original[part])]
        with Image.open(path) as player:
            require(player.n_frames == len(route) == proof['frames'] and player.size == (248,248),
                    'Unexpected render geometry or duration')
            for n, index in enumerate(route):
                player.seek(n)
                player.load()
                require(player.mode == 'RGBA' and player.info['duration'] == timing[index]['ms'],
                        'Render alpha or timing mismatch')
                # WebP may leave previous RGB bytes where alpha is exactly zero.
                # Canonicalize those bytes only. Keep even alpha=1 pixels verbatim.
                image = player.copy()
                image.paste((0,0,0,0), mask=image.getchannel('A').point(lambda v: 0 if v else 255))
                if index in frames:
                    require(not ImageChops.difference(image, frames[index]).getbbox(alpha_only=False),
                            'Shared segment changed between branches')
                else:
                    left,top,right,bottom = image.getchannel('A').getbbox()
                    require(x <= left < right <= x+w and y <= top < bottom <= y+h,
                            'Content outside decoded frame box')
                    frames[index] = image
    name = 'story_'+key
    folder = dest/name
    folder.mkdir()
    duration = sum(timing[i]['ms'] for i in indices)
    # Coordinates in the reviewed native render (248 px canvas, 52 px top pad).
    # The centered standing anchor is separate from the tight storage box.
    bounds = frames[0].getchannel('A').point(lambda a: 255 if a >= 64 else 0).getbbox()
    half = (bounds[2]-bounds[0])/2
    require(abs(bounds[3]-232)<=1 and abs(bounds[1]-52)<=1, 'Standing anchor moved')
    meta = dict(count=len(indices),fps=len(indices)*1000/duration,box=[x,y,w,h],fit_space='canvas',
                fit_box=[124-half,52,124+half,232])
    write(folder/'meta.json',meta)
    outputs = {'meta.json':digest(folder/'meta.json')}
    for j,index in enumerate(indices):
        path = folder/f'f_{j:03d}.png'
        if edited:
            soften_reflection(frames[index])
        frames[index].save(path,compress_level=5)
        outputs[path.name] = digest(path)
    note = approved['recut']['note'] if edited else approved['notes']
    story = dict(key=key, reviewed=True, fps=meta['fps'], ranges=row, click=cut.get('click'),
                 source=approved['source_sha256'], anchor_frame=0, anchor=outputs['f_000.png'],
                 raw_margin=approved['raw_margin_ltrb'], raw_safe=approved['raw_safe'],
                 keying={'ffmpeg':approved['matte']}, defects=[approved['notes'],*approved['source_standing_issues']],
                 edit=note, batch='20261215', source_ranges=original,
                 preview_sha256={e:r['sha256'] for e,r in approved['previews'].items()},
                 outputs=outputs)
    if edited:
        story['keying']['reflection'] = '180 px waterline, translucent fade at y=236..242'
    write(folder/'story.json',story)
    print(key,len(indices),digest(folder/'story.json'),flush=True)
    for a,b in [('enter','loop'),('loop','loop'),
                *(('loop',e) for e in CARDS[key].endings),
                *((e,'exit') for e in CARDS[key].endings),('exit','enter')]:
        try:
            _check_seam(_mask(folder/f'f_{row[a][1]-1:03d}.png'),_mask(folder/f'f_{row[b][0]:03d}.png'))
        except ValueError as exc:
            raise ValueError(f'{key} {a} to {b}: {exc}') from exc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    require(not args.output.resolve().is_relative_to((ROOT/'rig').resolve()), 'Stage outside rig')
    args.output.mkdir(parents=True,exist_ok=False)
    ledger = read(ROOT/'docs/validation-story-episodes-20261215.json')['inputs']
    require(ledger.keys() == CARDS.keys(), 'Missing release entry')
    for key in CARDS:
        assemble(args.source,args.output,key,ledger[key])


if __name__ == '__main__':
    main()
