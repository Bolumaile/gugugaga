"""Offline runtime checks and a retryable repair path shared by Windows launchers."""
import importlib
import json
from pathlib import Path
import subprocess
import sys

DEPENDENCIES = ('PySide6', 'PIL', 'numpy')


def check_runtime(import_module=importlib.import_module, version=None):
    version = sys.version_info if version is None else version
    issues, versions = [], {}
    if not (3, 11) <= tuple(version[:2]) <= (3, 13):
        issues.append('Supported Python versions: 3.11 through 3.13.')
    for name in DEPENDENCIES:
        try:
            module = import_module(name)
            versions[name] = getattr(module, '__version__', 'available')
        except (ImportError, OSError) as exc:
            issues.append(f'{name}: {exc}')
    return dict(ok=not issues, issues=issues, versions=versions,
                python=sys.executable, version='.'.join(map(str, version[:3])))


def repair_environment(python, requirements, probe, run=subprocess.run):
    try:
        result = probe(python)
    except OSError as exc:
        return dict(ok=False, issues=[f'Python unavailable: {exc}'])
    if result['ok']:
        return result
    if any('Supported Python' in issue for issue in result.get('issues', [])):
        return result
    try:
        installed = run([python, '-m', 'pip', 'install', '--disable-pip-version-check',
                         '-r', str(requirements)])
        if installed.returncode != 0:
            return dict(ok=False, issues=['Dependency installation failed; rerun setup.bat to retry.'])
        result = probe(python)
    except OSError as exc:
        return dict(ok=False, issues=[f'Environment repair failed: {exc}'])
    if not result['ok']:
        result['issues'].append('Installed packages still cannot be imported; setup was not completed.')
    return result


def check_required_assets(rig_dir):
    rig_dir = Path(rig_dir)
    try:
        meta = json.loads((rig_dir/'_stack.json').read_text(encoding='utf-8'))
        order = meta['order_back_to_front']
        if not isinstance(order, list) or not order or not all(isinstance(n, str) for n in order):
            raise ValueError('invalid layer order')
        required = [rig_dir/(name+'.png') for name in order]
        required += [rig_dir/'idle_front_base.png', rig_dir/'idle_front.json',
                     rig_dir/'idle_eye_l.png', rig_dir/'idle_eye_r.png', rig_dir/'_mask_envelope.png']
        missing = [p.name for p in required if not p.is_file()]
        if missing:
            raise ValueError('missing ' + ', '.join(missing))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise RuntimeError(f'必要素材缺失或损坏：{rig_dir}\n{exc}\n请完整解压或恢复项目素材。') from exc
