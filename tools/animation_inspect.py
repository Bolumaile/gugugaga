"""Inspect a trial RGBA sequence; automatic success never grants visual approval.

Raw inputs are the pre-crop RGBA frames used by vid_to_seq --mode rgba.
RGB/green-screen sources still use seq_accept_check --raw for their raw gate.
"""
import argparse
import json
from pathlib import Path
import sys

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core.sequence_catalog import validate_metadata
from seq_accept_check import A_TH, EDGE_MARGIN, post_gates, post_metrics
from vid_to_seq import file_identity


def inspect(raw, sequence):
    """Check source identity, all-alpha margins, lossless crop and standing gates."""
    raw, sequence = Path(raw), Path(sequence)
    meta, outputs = validate_metadata(sequence, deep=True)
    provenance = json.loads((sequence/'provenance.json').read_text(encoding='utf-8'))
    if (not isinstance(provenance, dict) or
            not isinstance(provenance.get('parameters'), dict) or
            not isinstance(provenance.get('outputs'), dict) or
            not isinstance(provenance.get('frames'), list)):
        raise ValueError('provenance needs parameters/outputs objects and a frames list')
    if provenance['parameters']['mode'] != 'rgba':
        raise ValueError('this inspector needs RGBA sources; use seq_accept_check for RGB raw frames')
    if len(outputs) < 3 or len(provenance['frames']) != len(outputs):
        raise ValueError('inspection needs at least three matching input/output frames')
    fit_frame = meta.get('fit_frame')
    if isinstance(fit_frame, bool) or not isinstance(fit_frame, int) or not 1 <= fit_frame <= len(outputs):
        raise ValueError('fit-frame must identify an existing prop-free standing frame')
    for name, digest in provenance['outputs'].items():
        if Path(name).name != name or file_identity(sequence/name)['sha256'] != digest:
            raise ValueError('output identity changed: ' + name)
    expected_outputs = {p.name for p in outputs} | {'meta.json'}
    if set(provenance['outputs']) != expected_outputs:
        raise ValueError('output identity list is incomplete')
    if provenance['parameters']['fit_frame'] != fit_frame:
        raise ValueError('fit-frame differs from conversion provenance')
    threshold = provenance['parameters']['alpha']
    if isinstance(threshold, bool) or not isinstance(threshold, int) or not 0 <= threshold < 255:
        raise ValueError('invalid reference alpha threshold')
    with Image.open(outputs[fit_frame-1]) as reference:
        reference_alpha = np.array(reference.convert('RGBA'))[..., 3]
    fy, fx = np.nonzero(reference_alpha > threshold)
    if not len(fx):
        raise ValueError('fit-frame has no visible reference body')
    expected_fit = [int(fx.min()), int(fy.min()), int(fx.max())+1, int(fy.max())+1]
    if meta.get('fit_box') != expected_fit:
        raise ValueError('fit_box does not match the selected reference frame')
    if any(isinstance(v, bool) or not isinstance(v, int) for v in meta['box']):
        raise ValueError('runtime box must use whole pixel coordinates')
    # The RGBA converter publishes a complete, already-cropped canvas. Rig's
    # reference coordinates use that canvas; a second crop can shift its anchor
    # even when the discarded pixels are transparent.
    if meta['box'] != [0, 0, reference_alpha.shape[1], reference_alpha.shape[0]]:
        raise ValueError('RGBA runtime box must match the complete output canvas')
    bx, by, bw, bh = meta['box']
    x, y, width, height = meta['src_box']
    source_width, source_height = meta['src_size']
    left, top, right, bottom = source_width, source_height, 0, 0
    semi_counts = []
    preserved = True
    runtime_preserved = True
    for identity, output in zip(provenance['frames'], outputs):
        name = identity['name']
        if Path(name).name != name or file_identity(raw/name) != identity:
            raise ValueError('source identity changed: ' + name)
        with Image.open(raw/name) as image:
            if image.size != (source_width, source_height):
                raise ValueError('raw canvas dimensions changed')
            if 'A' not in image.getbands() and 'transparency' not in image.info:
                raise ValueError('raw input has no alpha channel')
            source = np.array(image.convert('RGBA'))
        alpha = source[..., 3]
        ys, xs = np.nonzero(alpha > 0)
        if not len(xs):
            raise ValueError('empty raw frame')
        left, top = min(left, int(xs.min())), min(top, int(ys.min()))
        right, bottom = max(right, int(xs.max())+1), max(bottom, int(ys.max())+1)
        semi_counts.append(int(((alpha > 0) & (alpha < 255)).sum()))
        with Image.open(output) as image:
            rgba = image.convert('RGBA')
            preserved &= np.array_equal(np.array(rgba), source[y:y+height, x:x+width])
            bounds = rgba.getchannel('A').getbbox()
            runtime_preserved &= bool(bounds and bx <= bounds[0] and by <= bounds[1]
                                      and bx+bw >= bounds[2] and by+bh >= bounds[3])
    # Comparing only the retained rectangle misses effects that a cleaner
    # discarded outside it. The one shared crop must contain ALL nonzero alpha.
    preserved &= (x <= left and y <= top and x+width >= right and y+height >= bottom)
    margins = dict(left=left/source_width, top=top/source_height,
                   right=(source_width-right)/source_width,
                   bottom=(source_height-bottom)/source_height)
    safe = min(margins.values()) >= EDGE_MARGIN
    # Keep the legacy numerical gates unchanged. Props above alpha 40 can
    # affect these silhouette measurements; semantic body/prop checks stay manual.
    standing_results = []
    standing_ok = bool(post_gates(post_metrics(str(sequence)), sequence.name, standing_results))
    automatic = bool(safe and preserved and runtime_preserved and standing_ok)
    return dict(schema_version=1, automatic_pass=automatic,
                acceptance='pending_manual' if automatic else 'rejected_automatic',
                raw_visible=dict(threshold=0, minimum_margin=EDGE_MARGIN,
                                 margins=margins, safe=safe),
                standing=dict(threshold=A_TH, passed=standing_ok,
                              checks=[dict(passed=bool(r[0]), name=r[1], detail=r[2])
                                      for r in standing_results]),
                transparency=dict(pixel_preserved=bool(preserved), semi_pixels=semi_counts),
                runtime=dict(crop_preserved=bool(runtime_preserved), fit_frame=fit_frame,
                             reference_box=expected_fit),
                provenance_sha256=file_identity(sequence/'provenance.json')['sha256'],
                manual_pending=['prop-free reference frame', 'character appearance and body holes',
                                'bubble shape and fade on black/white/checkerboard/desktop',
                                '180/260/400px playback and user visual acceptance'])


def main(argv=None):
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument('--raw', type=Path, required=True)
    parser.add_argument('--sequence', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    if args.output.exists():
        parser.error('report exists; choose a new report path')
    try:
        report = inspect(args.raw, args.sequence)
    except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
        report = dict(automatic_pass=False, acceptance='rejected_input', error=str(exc))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x', encoding='utf-8') as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report['automatic_pass'] else 1


if __name__ == '__main__':
    sys.exit(main())
