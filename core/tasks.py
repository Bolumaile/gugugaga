"""Bounded, local task records stored with the existing backed-up preferences."""
import math
import re
from datetime import datetime, timedelta


def _local(value):
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return None
    if isinstance(value, datetime) and value.tzinfo is None:
        return value.replace(microsecond=0)


def edit_deadline(task, operation, now, due=None):
    """Changing a date starts a new reminder cycle. Never change task credit."""
    record = dict(task)
    if operation in ('change', 'clear'):
        record['revision'] = task.get('revision', 0) + 1
        for key in ('reminder_stage', 'snooze_until', 'due_at'):
            record.pop(key, None)
        if operation == 'change':
            value = _local(due)
            if value is None:
                return task
            record['due_at'] = value.isoformat()
    elif task.get('due_at') and not task['done']:
        if operation == 'off':
            record.pop('snooze_until', None)
            record['reminder_stage'] = 'off'
        elif operation == 'snooze':
            record['snooze_until'] = (now+timedelta(minutes=10)).isoformat(timespec='seconds')
            if record.get('reminder_stage') == 'off':
                record.pop('reminder_stage')
    return record


def collect_reminders(tasks, now):
    """Return one batch from the latest persisted revisions. No queued callbacks."""
    records, notices = [], []
    for task in tasks:
        records.append(task)
        due = _local(task.get('due_at'))
        stage = task.get('reminder_stage')
        if task['done'] or not due or stage == 'off':
            continue
        snooze = _local(task.get('snooze_until'))
        if snooze and now < snooze:
            continue
        remaining = due - now
        next_stage = 'due' if remaining <= timedelta() else 'early'
        if not snooze and (remaining > timedelta(minutes=10)
                           or stage in ('due', next_stage)):
            continue
        updated = dict(task)
        updated.pop('snooze_until', None)
        if remaining <= timedelta(minutes=10) and stage != 'due':
            updated['reminder_stage'] = next_stage
        records[-1] = updated
        notices.append((task['title'], due))
    return records, notices


def toggle_completion(task):
    """Return a new record and whether this is its first explicit completion."""
    done = not task['done']
    # Legacy completed tasks already had their first completion before upgrade.
    notify = done and task.get('completion_seen') is not True
    record = dict(task, done=done, completion_seen=True)
    if done:
        record.pop('snooze_until', None)
    return record, notify


def normalize_tasks(value):
    result, seen = [], set()
    if not isinstance(value, list):
        return result
    for item in value[:128]:
        if not isinstance(item, dict):
            continue
        identifier, title = item.get('id'), item.get('title')
        if (not isinstance(identifier, str) or not re.fullmatch(r'[a-zA-Z0-9_]{1,64}', identifier)
                or identifier in seen or not isinstance(title, str) or not title.strip()):
            continue
        seconds = item.get('seconds', 0)
        if isinstance(seconds, bool) or not isinstance(seconds, (float, int)):
            seconds = 0
        try:
            seconds = float(seconds)
        except OverflowError:
            seconds = 0
        if not math.isfinite(seconds) or seconds < 0:
            seconds = 0
        result.append(dict(id=identifier, title=' '.join(title.split())[:120],
                           done=item.get('done') is True, seconds=min(seconds, 315360000)))
        if item.get('completion_seen') is True:
            result[-1]['completion_seen'] = True
        record = result[-1]
        revision = item.get('revision')
        if type(revision) is int and 0 < revision < 2**63:
            record['revision'] = revision
        due = _local(item.get('due_at'))
        if due:
            record['due_at'] = due.isoformat()
            record.setdefault('revision', 1)
            stage = item.get('reminder_stage')
            if stage in ('early','due','off'):
                record['reminder_stage'] = stage
            snooze = _local(item.get('snooze_until'))
            if snooze and stage != 'off' and not record['done']:
                record['snooze_until'] = snooze.isoformat()
        seen.add(identifier)
    return sorted(result, key=lambda t:(t['done'], not t.get('due_at'), t.get('due_at','')))
