"""Versioned settings, bounded recovery and non-destructive mainline migration."""
from dataclasses import dataclass
import datetime
import hashlib
import json
import math
import os
import re
from pathlib import Path
import tempfile

SCHEMA_VERSION = 1


def log_diagnostic(path,event,message,max_bytes=256*1024):
    if event not in {'config_recovery','config_save_failed','data_paths','state_migration'}:
        raise ValueError('Unsupported diagnostic event')
    path=Path(path)
    row=dict(time=datetime.datetime.now(datetime.timezone.utc).isoformat(),pid=os.getpid(),
             event=event,message=str(message))
    try:
        path.parent.mkdir(parents=True,exist_ok=True)
        if path.exists() and path.stat().st_size>=max_bytes:
            os.replace(path,path.with_name(path.stem+'.previous.jsonl'))
        with path.open('a',encoding='utf-8') as stream:
            stream.write(json.dumps(row,ensure_ascii=False)+'\n')
        return True
    except OSError:
        return False


@dataclass(frozen=True)
class DataPaths:
    config: Path
    state: Path
    log: Path
    mode: str
    legacy_config: Path | None = None
    legacy_state: Path | None = None


def resolve_data_paths(root, executable=None, frozen=False, user_root=None, writable=None):
    root = Path(root).resolve()
    exe_dir = Path(executable).resolve().parent if executable else root
    override = os.environ.get('GUGUGAGA_DATA_DIR')
    runtime_override = os.environ.get('GUGUGAGA_RUNTIME_DIR')
    if runtime_override:
        directory=Path(runtime_override).resolve()
        return DataPaths(directory/('咕咕嘎嘎_skel_config.json' if frozen else 'skel_config.json'),
                         directory/'咕咕嘎嘎_state.json',directory/'咕咕嘎嘎_error.log','isolated')
    user = Path(user_root or override or (Path(os.environ.get('LOCALAPPDATA',Path.home()))/'Gugugaga'))
    if frozen:
        portable = (exe_dir/'portable.flag').is_file()
        directory = exe_dir if portable else user
        return DataPaths(directory/'咕咕嘎嘎_skel_config.json', directory/'咕咕嘎嘎_state.json',
                         directory/'咕咕嘎嘎_error.log', 'portable' if portable else 'user',
                         None if portable else exe_dir/'咕咕嘎嘎_skel_config.json',
                         None if portable else exe_dir/'咕咕嘎嘎_state.json')
    if writable is None:
        try:
            fd, probe = tempfile.mkstemp(prefix='.gugu-write-', dir=root)
            os.close(fd)
            os.remove(probe)
            writable = True
        except OSError:
            writable = False
    if writable:
        return DataPaths(root/'skel_config.json', root/'咕咕嘎嘎_state.json', root/'咕咕嘎嘎_error.log','source')
    directory=user/('development-'+hashlib.sha256(str(root).encode()).hexdigest()[:12])
    return DataPaths(directory/'skel_config.json', directory/'咕咕嘎嘎_state.json',
                     directory/'咕咕嘎嘎_error.log','source-fallback',root/'skel_config.json',root/'咕咕嘎嘎_state.json')


def _category_weights(value):
    """A missing entry means normal frequency. Bad values affect only that key."""
    from .sequence_catalog import CATEGORIES
    if not isinstance(value, dict):
        return {}
    result = {}
    for key in CATEGORIES:
        weight = value.get(key, 1)
        if type(weight) in (int, float) and .25 <= weight <= 4 and weight != 1:
            result[key] = float(weight)
    return result


def _fresh_defaults(defaults):
    return {key: value.copy() if isinstance(value, (list, dict)) else value
            for key, value in defaults.items()}


def normalize_settings(raw, defaults, height_range=(180,900)):
    from .tasks import normalize_tasks
    cfg = _fresh_defaults(defaults)
    if not isinstance(raw,dict):
        return cfg
    for key, default in defaults.items():
        value=raw.get(key,default)
        if key == 'sleep_variant':
            if value in ('classic','blanket','pillow'):
                cfg[key] = value
            continue
        if key == 'pass_key':
            if isinstance(value,str) and re.fullmatch('[A-Z]?',value):
                cfg[key] = value
            continue
        if key == 'roaming_mode':
            if value in ('stay','free','explore'):
                cfg[key] = value
            continue
        if key == 'motion':
            from .motion_preferences import normalize_motion
            cfg[key] = normalize_motion(value)
            continue
        if key == 'scene_dates':
            cfg[key] = {}
            if isinstance(value, dict):
                for scene in ('morning', 'late', 'lunch', 'tea'):
                    stamp = value.get(scene)
                    try:
                        cfg[key][scene] = datetime.date.fromisoformat(stamp).isoformat()
                    except (TypeError, ValueError):
                        pass
            continue
        if key == 'category_weights':
            cfg[key] = _category_weights(value)
            continue
        if key == 'tasks':
            cfg[key] = normalize_tasks(value)
            continue
        if isinstance(default, list):
            if isinstance(value, list):
                cfg[key] = list(dict.fromkeys(v for v in value[:128]
                    if isinstance(v, str) and re.fullmatch(r'[a-zA-Z0-9_]{1,64}', v)))
            continue
        if isinstance(default,bool):
            if isinstance(value,bool):
                cfg[key]=value
            continue
        if isinstance(value,bool):
            continue
        try:
            value=float(value)
        except (TypeError,ValueError,OverflowError):
            continue
        if not math.isfinite(value):
            continue
        if key in ('focus_minutes', 'break_minutes'):
            maximum = 180 if key == 'focus_minutes' else 60
            if 1 <= value <= maximum:
                cfg[key] = int(value)
        elif key=='height':
            cfg[key]=max(height_range[0],min(height_range[1],int(value)))
        elif key=='idle_speed':
            if .1 <= value <= 4:
                cfg[key]=value
        elif key=='typing_fps':
            if .5 <= value <= 60:
                cfg[key]=value
        elif 0 <= value <= 86400:
            cfg[key]=value
    placement=raw.get('placement')
    if isinstance(placement,dict):
        try:
            x,y=float(placement['x']),float(placement['y'])
            screen=placement['screen']
            grounded=placement['grounded']
            if (math.isfinite(x) and math.isfinite(y) and 0<=x<=1 and 0<=y<=1 and
                isinstance(screen,str) and len(screen)<=256 and isinstance(grounded,bool)):
                cfg['placement']=dict(screen=screen,x=x,y=y,grounded=grounded)
        except (KeyError,TypeError,ValueError,OverflowError):
            pass
    return cfg


def atomic_write(path, data):
    path=Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=None
    try:
        fd,tmp=tempfile.mkstemp(prefix='.skel-config-',suffix='.tmp',dir=path.parent)
        with os.fdopen(fd,'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp,path)
    finally:
        if tmp is not None and os.path.exists(tmp):
            os.remove(tmp)


class ConfigStore:
    def __init__(self,path,defaults,height_range=(180,900),legacy=None):
        self.path=Path(path)
        self.defaults=defaults
        self.height_range=height_range
        self.legacy=Path(legacy) if legacy else None
        self.backup=self.path.with_name(self.path.name+'.last-good.json')
        self.broken=self.path.with_name(self.path.name+'.broken.json')
        self.notices=[]
        self.error=None

    def _read(self,path):
        raw=json.loads(Path(path).read_text(encoding='utf-8'))
        if not isinstance(raw,dict):
            raise ValueError('settings must be a JSON object')
        version=raw.get('schema_version',0)
        if isinstance(version,bool) or not isinstance(version,int) or version<0:
            raise ValueError('invalid schema version')
        return raw

    def _payload(self,cfg):
        raw=normalize_settings(cfg,self.defaults,self.height_range)
        raw['schema_version']=SCHEMA_VERSION
        return json.dumps(raw,ensure_ascii=False,indent=2,allow_nan=False).encode('utf-8')

    def load(self):
        candidate=self.path
        if not candidate.exists() and self.legacy is not None and self.legacy.is_file():
            try:
                raw=self._read(self.legacy)
                if raw.get('schema_version',0)>SCHEMA_VERSION:
                    self.notices.append('旧主线配置来自更新版本，将只读使用。')
                    return normalize_settings(raw,self.defaults,self.height_range)
                atomic_write(self.path,self._payload(raw))
                self.notices.append('已导入旧主线设置，原文件保留。')
            except (OSError,ValueError,TypeError) as exc:
                self.notices.append('设置导入未完成：'+str(exc))
                candidate=self.legacy
        try:
            raw=self._read(candidate)
            if raw.get('schema_version',0)>SCHEMA_VERSION:
                self.notices.append('此配置来自更新版本，本版本不覆盖它。')
            return normalize_settings(raw,self.defaults,self.height_range)
        except FileNotFoundError:
            return _fresh_defaults(self.defaults)
        except (OSError,ValueError,TypeError) as exc:
            self.notices.append('配置读取失败：'+str(exc))
            try:
                atomic_write(self.broken,candidate.read_bytes())
            except OSError:
                pass
        try:
            raw=self._read(self.backup)
            if raw.get('schema_version',0)>SCHEMA_VERSION:
                raise ValueError('backup belongs to a future version')
            cfg=normalize_settings(raw,self.defaults,self.height_range)
            self.notices.append('已恢复最后有效配置。')
        except (OSError,ValueError,TypeError):
            cfg=_fresh_defaults(self.defaults)
            self.notices.append('无可用备份，已使用默认设置。')
        try:
            atomic_write(self.path,self._payload(cfg))
        except OSError as exc:
            self.notices.append('恢复设置本次生效，但无法写回：'+str(exc))
        return cfg

    def save(self,cfg):
        self.error=None
        try:
            previous=None
            try:
                previous=self._read(self.path)
            except (OSError,ValueError,TypeError):
                pass
            if previous is None and self.legacy is not None:
                try:
                    legacy=self._read(self.legacy)
                    if legacy.get('schema_version',0)>SCHEMA_VERSION:
                        self.error='旧配置来自更新版本，已保护原文件；本次设置不会持久化。'
                        return False
                except (OSError,ValueError,TypeError):
                    pass
            if previous is not None and previous.get('schema_version',0)>SCHEMA_VERSION:
                self.error='配置来自更新版本，已保护原文件；本次设置不会持久化。'
                return False
            if previous is not None:
                atomic_write(self.backup,self._payload(previous))
            payload=self._payload(cfg)
            atomic_write(self.path,payload)
            if not self.backup.exists():
                atomic_write(self.backup,payload)
            return True
        except (OSError,ValueError,TypeError) as exc:
            self.error=str(exc)
            return False


def migrate_state(paths):
    """Validate before migration; only a validated save can be a copy-failure fallback."""
    if paths.state.exists() or paths.legacy_state is None or not paths.legacy_state.is_file():
        return paths.state,None
    try:
        data=paths.legacy_state.read_bytes()
        raw=json.loads(data)
        if not isinstance(raw,dict) or raw.get('ver',1)!=1:
            raise ValueError('unsupported state save')
        for key in ('mood','energy','affection'):
            if not math.isfinite(float(raw[key])) or not 0 <= float(raw[key]) <= 100:
                raise ValueError('invalid state axis '+key)
        for key in ('ts','last_interaction'):
            if key in raw and not math.isfinite(float(raw[key])):
                raise ValueError('invalid state timestamp')
    except (OSError,ValueError,KeyError,TypeError,OverflowError) as exc:
        return paths.state,'旧相处存档无法验证，已保留原件并使用独立存档：'+str(exc)
    try:
        atomic_write(paths.state,data)
        return paths.state,'已复制旧主线相处存档，原件保留。'
    except OSError as exc:
        return paths.legacy_state,'相处存档导入未完成，将继续使用原件：'+str(exc)
