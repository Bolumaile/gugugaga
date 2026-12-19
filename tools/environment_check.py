import argparse
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core.environment import check_runtime, repair_environment


def probe(python):
    p = subprocess.run([python, str(Path(__file__).resolve()), '--json'],
                       capture_output=True, text=True, encoding='utf-8', errors='replace')
    try:
        return json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return dict(ok=False, issues=['Interpreter check failed: '+p.stderr.strip()])


def main():
    parser = argparse.ArgumentParser(description='Check runtime dependencies without installing developer tools.')
    parser.add_argument('--json', action='store_true')
    parser.add_argument('--repair', action='store_true')
    parser.add_argument('--python', default=sys.executable)
    parser.add_argument('--requirements', type=Path, default=ROOT/'requirements.txt')
    args = parser.parse_args()
    result = repair_environment(args.python, args.requirements, probe) if args.repair else check_runtime()
    if args.json:
        print(json.dumps(result, ensure_ascii=True))
    else:
        print('Runtime ready.' if result['ok'] else 'Runtime check failed. Run setup.bat or the debug launcher.')
        for issue in result.get('issues', []):
            print('  '+issue)
        for name, version in result.get('versions', {}).items():
            print(f'  {name}: {version}')
    return 0 if result['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
