"""Prioritized PIL workers; all shared-resource publication occurs in a Qt GUI slot."""
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass
import threading
from PySide6.QtCore import QObject, Qt, Signal, Slot
from .rig import decode_sequence
from .sequence_cache import SequenceCache, DEFAULT_BUDGET


@dataclass
class Job:
    generation: int
    name: str
    meta: dict
    priority: int
    order: int
    cancel: threading.Event
    future: object = None
    decoded_bytes: int = 0


class SequenceLoader(QObject):
    ready=Signal(str)
    failed=Signal(str,str)
    _result=Signal(object)

    def __init__(self,rig,decoder=decode_sequence,max_workers=4,budget=DEFAULT_BUDGET):
        super().__init__()
        self.rig=rig
        self.cache=SequenceCache(rig,budget)
        self.decoder=decoder
        self.max_workers=max_workers
        self.generation=0
        self._order=0
        self._closed=False
        self._pending={}
        self._active={}
        self._states={}
        self._loaded_once=set()
        self._pool=ThreadPoolExecutor(max_workers=max_workers,thread_name_prefix='pet-sequence')
        self._result.connect(self._publish,Qt.ConnectionType.QueuedConnection)

    def status(self,name):
        if self.rig.seqs.get(name):
            return 'ready'
        if name in self.rig._seq_errors:
            return 'failed'
        state=self._states.get(name,'unloaded')
        return 'unloaded' if state=='ready' else state

    @property
    def idle(self):
        return not self._pending and not self._active

    def was_evicted(self,name):
        """Distinguish a reload from a never-ready or failed initial load."""
        return (self.status(name) in ('unloaded','loading') and
                (name in self._loaded_once or name in self.cache.evicted))

    @property
    def workers_running(self):
        return any(j.future is not None and not j.future.done() for j in self._active.values())

    def request(self,name,priority=0,retry=False):
        if self._closed:
            return 'closed'
        if retry and name in self.rig._seq_meta:
            self.rig._seq_errors.pop(name,None)
            self._states[name]='unloaded'
        status=self.status(name)
        if status in ('ready','failed'):
            if status=='ready':
                self.cache.touch(name)
            return status
        if name not in self.rig._seq_meta:
            self.rig._seq_errors[name]='Missing sequence metadata'
            self._states[name]='failed'
            self.failed.emit(name,self.rig._seq_errors[name])
            return 'failed'
        if name in self._pending:
            self._pending[name].priority=max(priority,self._pending[name].priority)
            return 'loading'
        key=(self.generation,name)
        if key in self._active:
            return 'loading'
        self._order+=1
        self._pending[name]=Job(self.generation,name,dict(self.rig._seq_meta[name]),
                                priority,self._order,threading.Event())
        self._states[name]='loading'
        self._pump()
        return 'loading'

    def _pump(self):
        while not self._closed and self._pending and len(self._active)<self.max_workers:
            job=min(self._pending.values(),key=lambda j:(-j.priority,j.order))
            if not self.cache.reserve((job.generation,job.name),job.meta,
                                      necessary=job.priority>=30):
                if self._active:
                    break
                # Deferred prewarm must not deadlock readiness forever. A later
                # real use queues it again with a higher priority.
                self._pending.pop(job.name)
                self._states[job.name]='unloaded'
                continue
            self._pending.pop(job.name)
            self._active[(job.generation,job.name)]=job
            job.future=self._pool.submit(self._read,job)

    def _read(self,job):
        frames,error=None,None
        try:
            meta=dict(job.meta)
            meta['_decoded_progress']=lambda value:setattr(job,'decoded_bytes',value)
            frames=self.decoder(meta,job.cancel.is_set)
            if frames:
                job.decoded_bytes=sum(im.width*im.height*4 for im in frames)
            if frames is None and not job.cancel.is_set():
                error='Decoder returned no frames'
        except Exception as exc:
            error=str(exc)
        if not self._closed:
            self._result.emit((job.generation,job.name,frames,error,job.cancel.is_set()))

    @Slot(object)
    def _publish(self,result):
        generation,name,frames,error,cancelled=result
        self._active.pop((generation,name),None)
        self.cache.reservations.pop((generation,name),None)
        if self._closed or generation!=self.generation or cancelled:
            self._pump()
            return
        if error is not None:
            self._states[name]='failed'
            self.rig._seq_errors[name]=error
            self.failed.emit(name,error)
        else:
            self.rig.seqs[name]=frames
            self.rig._seq_pre.clear()
            self._states[name]='ready'
            self._loaded_once.add(name)
            self.cache.publish(name)
            self.ready.emit(name)
        self._pump()

    def replace_rig(self,rig):
        self.generation+=1
        for job in self._active.values():
            job.cancel.set()
        self._pending.clear()
        self._states.clear()
        self.rig=rig
        self._loaded_once.clear()
        # Reservations for cancelled workers still count until their results
        # arrive. Keep only metadata/bytes, never a reference to the old Rig.
        reservations=self.cache.reservations
        self.cache=SequenceCache(rig,self.cache.budget)
        self.cache.reservations=reservations

    def protect(self,names):
        self.cache.pinned=set(names)
        for name in names:
            if self.rig.seqs.get(name):
                self.cache.touch(name)
        self.cache.trim()
        self._pump()

    def memory_snapshot(self):
        result=self.cache.snapshot()
        result['decoded_in_flight']=sum(j.decoded_bytes for j in self._active.values())
        result['loading']=[dict(name=j.name,generation=j.generation,
                                decoded_bytes=j.decoded_bytes,
                                reserved=self.cache.reservations.get(k,0))
                           for k,j in self._active.items()]
        result['generation']=self.generation
        return result

    def cancel_pending(self):
        self.generation+=1
        for job in self._active.values():
            job.cancel.set()
        self._pending.clear()
        self._states.clear()

    def close(self,timeout=2):
        self._closed=True
        self.cancel_pending()
        futures=[j.future for j in self._active.values() if j.future is not None]
        self._pool.shutdown(wait=False,cancel_futures=True)
        if futures:
            _,not_done=wait(futures,timeout=timeout)
            if not_done:
                return False
        self._active.clear()
        return True
