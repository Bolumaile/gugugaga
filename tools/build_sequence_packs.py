"""Build optional local read caches without modifying original PNG assets."""
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT))
from core.sequence_catalog import scan_sequences
from core.sequence_pack import build_pack

def main():
    entries,errors=scan_sequences(ROOT/'rig')
    if errors:raise ValueError(errors)
    built=0
    for name,(_,frames) in entries.items():
        if build_pack(ROOT/'rig/seq'/name,frames):built+=1
    print(f'{built}/{len(entries)} bounded read caches built; all PNGs retained.')

if __name__=='__main__':main()
