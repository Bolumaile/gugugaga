"""Check publication candidates without printing credentials or private paths."""
from pathlib import Path
import json
import re
import subprocess
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import build

# Check literal drive paths, escaped JSON paths, and local Unix profiles.
LOCAL = re.compile(r'(?i)(?<![a-z0-9_])[a-z]:[\\/]|/(?:home|Users)/[^/\\\s]+/|file:/{3}')
ACCOUNT = re.compile(r'(?i)/ai-canvas/[A-Za-z0-9_-]{8,}'
                     r'|[?&](?:access_token|signature|auth_key|x-amz-signature)=[\w%-]{8,}'
                     r'|\b(?:project|canvas|submit|request|node|account|device)_?id'
                     r"""['"]?\s*[:=]\s*['"][\w-]{16,}['"]""")
SECRET = re.compile(
    r'-----BEGIN (?:\w+ )?PRIVATE KEY-----'
    r'|(?:github_pat_|gh[pousr]_|sk-|xox[baprs]-)[a-zA-Z0-9_-]{20,}'
    r'|(?:AKIA|ASIA)[A-Z0-9]{16}'
    r'|(?i:https?://[^/\s@]+:[^/@\s]+@|Bearer\s+[\w.+/=-]{16,})'
    r'|\b(?i:(?:password|passwd|api[_-]?key|access[_-]?token|client[_-]?secret)'
    r"""['"]?\s*[:=]\s*['"][^'"\r\n]{5,}['"])""")
PRIVATE = re.compile(
    r'(?i)(?:^|/)(?:\.env(?:\..*)?|\.scratch|__pycache__|node_modules|_canvas_job|'
    r'[^/]*\.(?:log|pyc|pfx|p12|pem|key|tmp|jsonl|sqlite3?|dmp)|'
    r'gugu-[^/]*\.json|(?:.*_)?skel_config[^/]*\.json|.*_state\.json)(?:/|$)')
TEXT = {'.py','.bat','.cmd','.md','.txt','.json','.ps1','.yml','.yaml','.toml','.ini','.html','.js','.csv'}


def published_paths():
    if (ROOT/'.git').exists():
        raw = subprocess.check_output(
            ['git','ls-files','-z','--cached','--others','--exclude-standard'],cwd=ROOT)
        return [ROOT/name for name in raw.decode('utf-8').split('\0') if name]
    return [p for name in ('core','tools','rig','docs') for p in (ROOT/name).rglob('*')
            if p.is_file() and not {'__pycache__','_check','_scratch','_canvas_job'} & set(p.parts)] + [
            p for p in ROOT.iterdir() if p.is_file() and p.suffix in ('.py','.bat','.md')]


class Publication(unittest.TestCase):
    def test_patterns_use_artificial_input(self):
        self.assertTrue(LOCAL.search('Q'+':/sample/a'))
        self.assertTrue(SECRET.search('ghp_'+'a'*26))
        self.assertTrue(SECRET.search(' = '.join(['password',repr('sample-value')])))
        self.assertTrue(PRIVATE.search('tmp/gugu-notes.json'))
        self.assertTrue(ACCOUNT.search('/ai-canvas/'+'12345678'))

    def test_publishable_files(self):
        issues=[]
        for path in published_paths():
            name=path.relative_to(ROOT).as_posix()
            if PRIVATE.search(name):
                issues.append((name,'private file'))
            if path.suffix.lower() not in TEXT or not path.is_file():
                continue
            data=path.read_bytes()
            text=data.decode('gb18030' if path.suffix.lower()=='.bat' else 'utf-8-sig')
            for tag,pattern in [('local path',LOCAL),('credential pattern',SECRET),
                                ('private link or identifier',ACCOUNT)]:
                hit=pattern.search(text)
                if hit:
                    issues.append((name,tag,text.count('\n',0,hit.start())+1))
        self.assertFalse(issues, f'{len(issues)} publication risks, first files: {issues[:5]}')

    def test_build_does_not_serialize_worktree_filenames(self):
        marker='private-note-name.txt'
        with patch.object(build.subprocess,'run',side_effect=lambda args,**kw:
                subprocess.CompletedProcess(args,0,stdout=marker if 'status' in args else '0'*40)):
            manifest=build.source_manifest([])
        self.assertNotIn(marker,json.dumps(manifest))
        self.assertIs(manifest['dirty'],True)

    def test_launcher_uses_project_or_current_profile(self):
        for path in ROOT.glob('*咕咕嘎嘎.bat'):
            data=path.read_bytes()
            self.assertNotIn(b'\n',data.replace(b'\r\n',b''))
            text=data.decode('gbk')
            self.assertLess(text.index('%~dp0.venv'),text.index('%USERPROFILE%'))
            self.assertIn('environment_check.py',text)


if __name__=='__main__':
    unittest.main(verbosity=2)
