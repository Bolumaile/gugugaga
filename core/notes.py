"""Local notes. Task links use stable identifiers and never own the tasks."""
from datetime import datetime
import uuid
from PySide6.QtCore import QObject, Signal
from .local_store import LocalStore


def valid_notes(data):
    return isinstance(data,dict) and all(
        isinstance(key,str) and isinstance(row,dict)
        and all(isinstance(row.get(k),str) for k in ('body','modified'))
        and all(type(row.get(k)) is bool for k in ('pinned','archived'))
        and (row.get('task') is None or isinstance(row.get('task'),str))
        for key,row in data.items())


class NoteStore(QObject):
    changed = Signal()

    def __init__(self, directory):
        super().__init__()
        self.store = LocalStore(directory,'notes',{},valid_notes)
        self.path = self.store.path

    @property
    def rows(self):
        return self.store.data

    def _save(self, rows):
        if not self.store.commit(rows):
            return False
        self.changed.emit()
        return True

    def put(self, body, key=None, *, task=None, pinned=False, archived=False):
        if not body.strip():
            return None
        key = key or uuid.uuid4().hex
        row = dict(task=task, body=body, pinned=pinned, archived=archived,
                   modified=datetime.now().isoformat())
        if self._save({**self.rows, key: row}):
            return key

    def remove(self, key):
        return self._save({i:row for i,row in self.rows.items() if i != key})

    def unlink_missing(self, tasks):
        known = {t['id'] for t in tasks} | {None}
        rows = {i:(row if row.get('task') in known else dict(row,task=None))
                for i,row in self.rows.items()}
        return rows == self.rows or self._save(rows)

    def find(self, query='', task=None, archived=False):
        return sorted((i for i,row in self.rows.items() if row['archived']==archived
                       and (task is None or task==row['task'])
                       and query.casefold() in row['body'].casefold()),
                      key=lambda i:(self.rows[i]['pinned'],self.rows[i]['modified']), reverse=True)
