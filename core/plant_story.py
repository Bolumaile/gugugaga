"""A single slow garden. A missed day never accrues growth debt."""
from datetime import date
import uuid
from .local_store import LocalStore


def valid(data):
    if not isinstance(data,dict) or not data:
        return data == {}
    try:
        return (isinstance(data['id'],str) and type(data['stage']) is int and 0<=data['stage']<=4
                and all(type(data[k]) is bool for k in ('watered','delivered'))
                and date.fromisoformat(data['day']).isoformat()==data['day'])
    except (KeyError, TypeError, ValueError):
        return False


class Plant(LocalStore):
    titles = ('刚种下的种子','探出小芽','长出新叶','开出一朵花','她想亲手送给你')

    def __init__(self, directory):
        super().__init__(directory,'plant',{},valid)

    @property
    def pending(self):
        return bool(self.data and self.data['stage']==4 and not self.data['delivered'])

    def start(self, today):
        return not self.data and self.commit(dict(id=uuid.uuid4().hex,stage=0,day=today.isoformat(),
                                                 watered=False,delivered=False))

    def visit(self, today):
        if not self.data or today.isoformat()<=self.data['day'] or self.data['stage']>=4:
            return False
        return self.commit(dict(self.data,day=today.isoformat(),stage=self.data['stage']+1,watered=False))

    def water(self, today):
        if not self.data or self.data['stage']>=4 or today.isoformat()<self.data['day']:
            return False
        if today.isoformat()>self.data['day'] and not self.visit(today):
            return False
        if self.pending:
            return False
        return self.data['watered'] or self.commit(dict(self.data,watered=True))

    def confirm(self, identifier):
        return self.pending and self.data['id']==identifier and self.commit(dict(self.data,delivered=True))
