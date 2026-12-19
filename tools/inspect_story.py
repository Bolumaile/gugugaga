"""Offline preflight for a converted parent clip, before copying into rig/seq."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.story_catalog import inspect_bundle


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('folder','source','anchor'):
        parser.add_argument('--'+name,type=Path,required=True)
    args = parser.parse_args()
    result = inspect_bundle(args.folder,args.source,args.anchor)
    print(result.name, result.count, result.fps, result.ranges)


if __name__ == '__main__':
    main()
