"""One atomic document for factual local events and their rewards."""
from datetime import date
import hashlib
import math
from .local_store import LocalStore

ITEMS = {'shell_secret':('贝壳','贝壳里的秘密'), 'precious_pebble':('小石头','一颗石头的待遇'),
         'tomorrow_candy':('糖果','给明天留一颗糖'), 'hidden_bouquet':('花','种子开花送给你')}
GOALS = {'pat':100, 'cross':1, 'focus':180000}
AWARDS = {'pat':'摸头一百次','cross':'第一次跨屏旅行','focus':'一起专注五十小时'}
FACTS = {'pat':'今天被摸摸头了。','cross':'今天飞到另一块屏幕了。','focus':'今天一起专心做了点事。',
         'shell_secret':'听了贝壳里的秘密。','precious_pebble':'珍藏了一颗小石头。',
         'tomorrow_candy':'给明天留了一颗糖。','hidden_bouquet':'把亲手种的花送给你了。'}
GROUPS = ('items','diary','awards')


def valid(data):
    try:
        return (isinstance(data,dict) and all(type(data['enabled'][k]) is bool for k in GROUPS)
                and all(type(data['progress'][k]) in (int,float)
                        and 0 <= data['progress'][k] <= v for k,v in GOALS.items())
                and isinstance(data['seen'],list)
                and all(isinstance(token,str) and len(token)==32 for token in data['seen'])
                and all(isinstance(data[k],dict) for k in GROUPS)
                and all(key in allowed and date.fromisoformat(day).isoformat()==day
                        for field,allowed in [('items',ITEMS),('awards',GOALS)]
                        for key,day in data[field].items())
                and all(date.fromisoformat(day).isoformat()==day and isinstance(keys,list)
                        and all(k in FACTS for k in keys) for day,keys in data['diary'].items()))
    except (KeyError,TypeError,ValueError):
        return False


class Records(LocalStore):
    def __init__(self, directory):
        # Never restore a deleted diary entry from an older copy.
        super().__init__(directory,'records',dict(enabled=dict.fromkeys(GROUPS,True),
                         progress=dict.fromkeys(GOALS,0), seen=[], items={}, awards={}, diary={}),
                         valid,backup=False)
        self.pending = {}

    def event(self, kind, source, today, amount=1):
        if (kind not in FACTS or not source or type(amount) not in (int,float)
                or not math.isfinite(amount) or amount<=0):
            return False
        token = hashlib.blake2s(f'{kind}/{source}'.encode(),digest_size=16).hexdigest()
        if token in self.data['seen']:
            return True
        allowed = {k for k in GROUPS if self.data['enabled'][k]}
        self.pending.setdefault(token,(kind,today.isoformat(),amount,allowed))
        return self._save_pending(token)

    def retry(self):
        return all(self._save_pending(token) for token in list(self.pending))

    def _save_pending(self, token):
        kind,day,amount,allowed = self.pending[token]
        doc = self.data.copy()
        if 'items' in allowed and kind in ITEMS and kind not in doc['items']:
            doc['items'] = {**doc['items'],kind:day}
        if 'awards' in allowed and kind in GOALS and kind not in doc['awards']:
            progress = min(GOALS[kind],doc['progress'][kind]+amount)
            doc['progress'] = {**doc['progress'],kind:progress}
            if progress==GOALS[kind]:
                doc['awards'] = {**doc['awards'],kind:day}
        facts = doc['diary'].get(day,[])
        if 'diary' in allowed and kind not in facts:
            doc['diary'] = {**doc['diary'],day:[*facts,kind]}
        if doc!=self.data:
            doc['seen'] = [*doc['seen'],token]
            if not self.commit(doc):
                return False
        del self.pending[token]
        return True

    def _forget_pending(self, group, day=None):
        for _,stamp,_,allowed in self.pending.values():
            if not day or day==stamp:
                allowed.discard(group)

    def enable(self, group, value):
        if group not in GROUPS or not self.commit(dict(self.data,
                enabled={**self.data['enabled'],group:value})):
            return False
        if not value:
            self._forget_pending(group)
        return True

    def clear(self, group, day=None):
        if group not in GROUPS or (day and group!='diary'):
            return False
        doc = self.data.copy()
        doc[group] = {k:v for k,v in doc[group].items() if day and day!=k}
        if group=='awards':
            doc['progress'] = dict.fromkeys(GOALS,0)
        # Keep anonymous receipts so delayed callbacks cannot restore deleted records.
        if not self.commit(doc):
            return False
        self._forget_pending(group,day)
        return True
