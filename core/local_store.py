"""Atomic small private documents, independent of preferences and pet stats."""
import json
from pathlib import Path
from .config_store import atomic_write


class LocalStore:
    def __init__(self, directory, name, default, valid, *, backup=True):
        self.path = Path(directory)/('gugu-'+name+'.json')
        self.backup = self.path.with_suffix('.last-good.json') if backup else None
        self.valid = valid
        self.data = default
        self.readonly = self.recovered = False
        self._good = None
        for candidate in (self.path, self.backup):
            if candidate is None:
                break
            try:
                raw = candidate.read_bytes()
                document = json.loads(raw)
                if not isinstance(document,dict):
                    continue
                if type(document.get('version')) is int and document['version'] > 1:
                    self.readonly = True
                    break
                if document.get('version') != 1 or not valid(document.get('data')):
                    continue
                self.data = document['data']
                self._good = raw
                self.recovered = candidate != self.path
                break
            except (FileNotFoundError, ValueError, TypeError, RecursionError):
                continue
            except OSError:
                self.readonly = True
                break

    def commit(self, data):
        if self.readonly or not self.valid(data):
            return False
        try:
            raw = json.dumps(dict(version=1,data=data), ensure_ascii=False, allow_nan=False).encode()
            if self.backup is not None and self._good:
                atomic_write(self.backup, self._good)
            atomic_write(self.path, raw)
        except (OSError, ValueError, TypeError):
            return False
        self._good, self.data = raw, data
        return True
